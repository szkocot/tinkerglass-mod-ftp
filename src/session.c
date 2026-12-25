// SPDX-License-Identifier: AGPL-3.0-or-later
/* Each worker owns exactly one control connection and at most one passive transfer. */
#include "ftp.h"
#include "tls.h"
#include <arpa/inet.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <poll.h>
#include <netinet/tcp.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

typedef struct {
    ftp_env env;
    int pasv, user, auth, failures, dead, pbsz, prot;
    ftp_io ctl;
    ftp_tls tls;
    struct in_addr peer;
    char cwd[FTP_PATH];
    off_t rest;
} session;

static void reset_passive(session *s) { if(s->pasv>=0)close(s->pasv); s->pasv=-1; }
static void reply(session *s,const char *msg) {
    if(!ftp_io_write(&s->ctl,msg,strlen(msg)) || !ftp_io_write(&s->ctl,"\r\n",2)) s->dead=1;
}
static void replyf(session *s,const char *fmt,...) {
    char b[2048]; va_list va; va_start(va,fmt); int n=vsnprintf(b,sizeof b,fmt,va); va_end(va);
    if(n<0 || (size_t)n>=sizeof b){s->dead=1;return;} reply(s,b);
}
static int timeouts(int fd) {
    const struct timeval tv={.tv_sec=FTP_IDLE_SEC};
    return !setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&tv,sizeof tv) && !setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&tv,sizeof tv);
}
int ftp_listen(struct in_addr addr,int port,int backlog) {
    int fd=socket(AF_INET,SOCK_STREAM,0); if(fd<0) return -1;
    struct sockaddr_in sa={.sin_family=AF_INET,.sin_port=htons((unsigned short)port),.sin_addr=addr};
    int one=1; (void)setsockopt(fd,SOL_SOCKET,SO_REUSEADDR,&one,sizeof one);
    if(!addr.s_addr || port<0 || port>65535 || bind(fd,(struct sockaddr *)&sa,sizeof sa) || listen(fd,backlog)) {
        close(fd);return -1;
    }
    return fd;
}
static void passive(session *s,int extended) {
    reset_passive(s); int fd=ftp_listen(s->env.addr,0,1);
    struct sockaddr_in a={0}; socklen_t len=sizeof a;
    if(fd<0 || getsockname(fd,(struct sockaddr *)&a,&len)) {if(fd>=0)close(fd);reply(s,"425 Cannot open passive socket.");return;}
    s->pasv=fd; int p=ntohs(a.sin_port);
    if(extended) replyf(s,"229 Entering Extended Passive Mode (|||%d|).",p);
    else {uint32_t x=ntohl(a.sin_addr.s_addr); replyf(s,"227 Entering Passive Mode (%u,%u,%u,%u,%d,%d).",x>>24,(x>>16)&255,(x>>8)&255,x&255,p>>8,p&255);}
}
static int data_socket(session *s,ftp_io *io) {
    if(s->pasv<0){reply(s,"425 Use PASV or EPSV first.");return -1;}
    reply(s,"150 Opening data connection.");
    struct pollfd p={.fd=s->pasv,.events=POLLIN}; struct sockaddr_in a={0}; socklen_t len=sizeof a;
    int fd=poll(&p,1,10000)>0 && (p.revents&POLLIN) ? accept(s->pasv,(struct sockaddr *)&a,&len) : -1;
    reset_passive(s);
    if(fd<0 || a.sin_family!=AF_INET || a.sin_addr.s_addr!=s->peer.s_addr || !timeouts(fd)) {
        if(fd>=0)close(fd);
        reply(s,"425 No matching data connection.");return -1;
    }
    io->fd=fd;
    if(s->env.ftps && ftp_tls_begin(&s->tls,io,1)) {
        close(fd);reply(s,"425 FTPS requires the authenticated control TLS session.");return -1;
    }
    return fd;
}
static int same_file(const struct stat *a,const struct stat *b) {
    return a->st_dev==b->st_dev && a->st_ino==b->st_ino && a->st_size==b->st_size && a->st_nlink==1 && b->st_nlink==1 &&
#ifdef __APPLE__
        a->st_mtimespec.tv_sec==b->st_mtimespec.tv_sec && a->st_mtimespec.tv_nsec==b->st_mtimespec.tv_nsec;
#else
        a->st_mtim.tv_sec==b->st_mtim.tv_sec && a->st_mtim.tv_nsec==b->st_mtim.tv_nsec;
#endif
}
static int copy_movie(int fd,ftp_io *data,const struct stat *at,off_t pos) {
    if(lseek(fd,pos,SEEK_SET)!=pos) return 0;
    unsigned char buf[64*1024]; struct stat now;
    while(pos<at->st_size) {
        size_t n=(size_t)((at->st_size-pos)>(off_t)sizeof buf ? (off_t)sizeof buf : at->st_size-pos);
        if(fstat(fd,&now) || !same_file(at,&now))return 0;
        ssize_t got=read(fd,buf,n);
        if(got<0 && errno==EINTR)continue;
        if(got<=0 || !ftp_io_write(data,buf,(size_t)got))return 0;
        pos+=got;
    }
    return !fstat(fd,&now) && same_file(at,&now);
}
static int timestamp(time_t t,char *out,size_t cap,const char *fmt) {
    struct tm tm;
    return gmtime_r(&t,&tm) && strftime(out,cap,fmt,&tm)>0;
}
static int entry(char *out,size_t n,const char *name,const struct stat *st,int form) {
    char date[32]; int dir=S_ISDIR(st->st_mode);
    if(form==0) return snprintf(out,n,"%s\r\n",name);
    if(!timestamp(st->st_mtime,date,sizeof date,form==1?"%b %d %Y":"%Y%m%d%H%M%S"))return -1;
    if(form==1) return snprintf(out,n,"%cr-%cr-%cr-%c 1 media media %lld %s %s\r\n",
        dir?'d':'-',dir?'x':'-',dir?'x':'-',dir?'x':'-',(long long)st->st_size,date,name);
    if(dir) return snprintf(out,n,"type=dir;modify=%s;perm=el; %s\r\n",date,name);
    return snprintf(out,n,"type=file;size=%lld;modify=%s;perm=r; %s\r\n",(long long)st->st_size,date,name);
}
static int list_dir(int fd,ftp_io *data,int form,dev_t dev) {
    DIR *d=fdopendir(fd);
    if(!d){close(fd);return 0;}
    int ok=1;unsigned count=0;
    for(;;) {
        errno=0; struct dirent *e=readdir(d); if(!e){if(errno)ok=0;break;}
        if(++count>FTP_LIST_MAX){ok=0;break;}
        const char *name=e->d_name;
        if(!ftp_visible(name))continue;
        struct stat st; if(fstatat(dirfd(d),name,&st,AT_SYMLINK_NOFOLLOW) || st.st_dev!=dev)continue;
        if(!S_ISDIR(st.st_mode) && !(S_ISREG(st.st_mode) && st.st_nlink==1 && ftp_movie(name))) continue;
        char line[1024]; int n=entry(line,sizeof line,name,&st,form);
        if(n<0 || (size_t)n>=sizeof line || !ftp_io_write(data,line,(size_t)n)){ok=0;break;}
    }
    closedir(d);return ok;
}
static void transfer(session *s,const char *cmd,const char *arg) {
    int retr=!strcmp(cmd,"RETR"); off_t pos=retr?s->rest:0; if(retr)s->rest=0;
    if(s->pasv<0){reply(s,"425 Use PASV or EPSV first.");return;}
    int guard=ftp_guard(&s->env);
    if(guard){reset_passive(s);reply(s,"450 Card or link unavailable; download paused.");if(guard<0)s->dead=1;return;}
    char path[FTP_PATH];struct stat st;
    if(!retr && !strcmp(cmd,"LIST") && (!strcmp(arg,"-a") || !strcmp(arg,"-la") || !strcmp(arg,"-al")))arg="";
    int fd=ftp_path(s->cwd,arg,path)==0 ? ftp_open(s->env.root,path,!retr,&st) : -1;
    if(fd<0 || (retr && pos>st.st_size)) {
        if(fd>=0)close(fd);
        reset_passive(s);reply(s,"550 Not available.");return;
    }
    ftp_io data={0}; if(data_socket(s,&data)<0){close(fd);return;}
    int ok;
    if(retr){ok=copy_movie(fd,&data,&st,pos);close(fd);}
    else ok=list_dir(fd,&data,!strcmp(cmd,"NLST")?0:!strcmp(cmd,"LIST")?1:2,st.st_dev);
    if(!ftp_io_finish(&data,ok))ok=0; reply(s,ok?"226 Transfer complete.":"426 Transfer interrupted.");
}
static void dispatch(session *s,char *line) {
    char *arg=strchr(line,' '); if(arg)*arg++=0;else arg=line+strlen(line);
    for(char *p=line;*p;p++) *p=(char)toupper((unsigned char)*p);
#define IS(x) (!strcmp(line,x))
    if(IS("QUIT")){reply(s,"221 Goodbye.");s->dead=1;return;}
    if(IS("FEAT")){
        reply(s,s->env.ftps?"211-Features:\r\n AUTH TLS\r\n PBSZ\r\n PROT\r\n EPSV\r\n PASV\r\n REST STREAM\r\n SIZE\r\n MDTM\r\n MLST type*;size*;modify*;perm*;\r\n UTF8\r\n211 End":"211-Features:\r\n EPSV\r\n PASV\r\n REST STREAM\r\n SIZE\r\n MDTM\r\n MLST type*;size*;modify*;perm*;\r\n UTF8\r\n211 End");return;
    }
    if(IS("SYST")){reply(s,"215 UNIX Type: L8");return;}
    if(IS("NOOP")){reply(s,"200 OK.");return;}
    if(IS("AUTH")){
        if(!s->env.ftps){reply(s,"502 TLS unavailable; trusted LAN only.");return;}
        if(s->ctl.secure || strcasecmp(arg,"TLS")){reply(s,"534 Explicit AUTH TLS only.");return;}
        reply(s,"234 Proceed with TLS.");
        if(s->dead || ftp_tls_begin(&s->tls,&s->ctl,0))s->dead=1;
        return;
    }
    if(s->env.ftps && !s->ctl.secure){reply(s,"534 TLS required before login.");return;}
    if(IS("CCC")){reply(s,"534 Clear control channel is not supported.");return;}
    if(IS("PBSZ")) {
        if(s->ctl.secure && !strcmp(arg,"0")){s->pbsz=1;reply(s,"200 PBSZ=0.");}
        else reply(s,"503 TLS and PBSZ 0 required.");
        return;
    }
    if(IS("PROT")) {
        if(s->ctl.secure && s->pbsz && !strcasecmp(arg,"P")){s->prot=1;reply(s,"200 Data protection required.");}
        else reply(s,"534 PROT P required; no clear data.");
        return;
    }
    if(IS("USER")){reset_passive(s);s->auth=0;s->rest=0;strcpy(s->cwd,"/");s->user=!strcmp(arg,s->env.user);reply(s,"331 Password required.");return;}
    if(IS("PASS")) {
        s->auth=s->user && ftp_password(arg,s->env.password); s->user=0;
        reply(s,s->auth?"230 Logged in.":"530 Login incorrect.");
        if(!s->auth && ++s->failures>=3)s->dead=1;
        return;
    }
    if(!s->auth){reply(s,"530 Log in first.");return;}
    if(s->env.ftps && !s->prot && (IS("PASV")||IS("EPSV")||IS("RETR")||IS("LIST")||IS("MLSD")||IS("NLST"))){reply(s,"534 PBSZ 0 and PROT P required.");return;}
    if(IS("EPSV")||IS("PASV")) {
        if(*arg && !(IS("EPSV") && !strcmp(arg,"1"))){reply(s,"522 IPv4 passive only.");return;}
        passive(s,IS("EPSV"));return;
    }
    if(IS("PWD")||IS("XPWD")){replyf(s,"257 \"%s\"",s->cwd);return;}
    if(IS("TYPE")){reply(s,(!strcasecmp(arg,"I")||!strcasecmp(arg,"L 8")||!strcasecmp(arg,"A"))?"200 Type set.":"504 Unsupported type.");return;}
    if(IS("OPTS")){reply(s,!strcasecmp(arg,"UTF8 ON")?"200 UTF-8.":"501 Unsupported option.");return;}
    if(IS("MODE")||IS("STRU")){reply(s,!strcasecmp(arg,IS("MODE")?"S":"F")?"200 OK.":"504 Unsupported.");return;}
    if(IS("ABOR")){reset_passive(s);s->rest=0;reply(s,"226 No transfer running.");return;}
    if(IS("REST")){
        if(!*arg || strspn(arg,"0123456789")!=strlen(arg)){reply(s,"501 Invalid offset.");return;}
        errno=0;uintmax_t off=strtoumax(arg,NULL,10);
        if(errno || off>INT64_MAX){reply(s,"501 Invalid offset.");return;}
        s->rest=(off_t)off;reply(s,"350 Offset accepted.");return;
    }
    if(IS("RETR")||IS("LIST")||IS("NLST")||IS("MLSD")){transfer(s,line,arg);return;}
    int dir=IS("CWD")||IS("CDUP"); int mlst=IS("MLST");
    if(dir||IS("SIZE")||IS("MDTM")||mlst) {
        char path[FTP_PATH];struct stat st;
        if(IS("CDUP"))arg=!strcmp(s->cwd,"/")?"":"..";
        int fd=-1;
        if(!ftp_path(s->cwd,arg,path)){fd=ftp_open(s->env.root,path,dir,&st);if(fd<0 && mlst)fd=ftp_open(s->env.root,path,1,&st);}
        if(fd<0){reply(s,"550 Not available.");return;}
        close(fd);
        if(dir){strcpy(s->cwd,path);reply(s,"250 Directory changed.");}
        else if(IS("SIZE"))replyf(s,"213 %lld",(long long)st.st_size);
        else if(mlst){char facts[1200];int n=entry(facts,sizeof facts,path,&st,2);if(n<2 || (size_t)n>=sizeof facts){reply(s,"451 Cannot list.");return;}facts[n-2]=0;replyf(s,"250-Listing\r\n %s\r\n250 End",facts);}
        else {char date[32];if(timestamp(st.st_mtime,date,sizeof date,"%Y%m%d%H%M%S"))replyf(s,"213 %s",date);else reply(s,"451 No time.");}
        return;
    }
    reply(s,"502 Read-only passive FTP; command not implemented.");
#undef IS
}
void ftp_session(const ftp_env *env,int ctl,struct in_addr peer) {
    session s={.env=*env,.ctl={.fd=ctl},.pasv=-1,.peer=peer,.cwd="/"};
    alarm(FTP_SESSION_SEC);if(!timeouts(ctl))return;
    int one=1;(void)setsockopt(ctl,IPPROTO_TCP,TCP_NODELAY,&one,sizeof one);
    if(env->ftps && ftp_tls_init(&s.tls,env->identity_tls)){
        reply(&s,"421 FTPS initialization failed.");ftp_tls_free(&s.tls);return;
    }
    reply(&s,env->ftps?"220 TinkerGlass recordings. Explicit FTPS required.":"220 TinkerGlass recordings. Read-only FTP.");
    for(unsigned commands=0;commands<2000 && !s.dead;commands++) {
        char line[1024];size_t n=0;int c;
        while((c=ftp_io_getc(&s.ctl))!=EOF && c!='\n') {
            if(n+1>=sizeof line || c==0 || (c<32 && c!='\r') || c==127){s.dead=1;break;}
            line[n++]=(char)c;
        }
        if(s.dead || c==EOF)break;
        if(n && line[n-1]=='\r')--n;
        line[n]=0;if(strchr(line,'\r'))break;
        dispatch(&s,line);
    }
    reset_passive(&s);ftp_io_finish(&s.ctl,1);if(env->ftps)ftp_tls_free(&s.tls);
}
