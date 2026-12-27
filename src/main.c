// SPDX-License-Identifier: AGPL-3.0-or-later
/* No hooks or autonomous start. The supervisor never waits for a client's I/O. */
#include "ftp.h"
#include "tls.h"
#include "tg_status.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/prctl.h>
#endif

static volatile sig_atomic_t stopping;
static void stop(int unused) { (void)unused; stopping=1; }
static long long millis(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)) return -1;
    return (long long)t.tv_sec*1000+t.tv_nsec/1000000;
}
static void reap(pid_t jobs[FTP_SESSIONS], int end) {
    /* Signal all workers first; a stuck card read must not delay the other cancellations.
     * Only unreaped children owned by THIS process, never an external PID. */
    if(end) for(int i=0;i<FTP_SESSIONS;i++) if(jobs[i]>0) (void)kill(jobs[i],SIGKILL);
    for(int i=0;i<FTP_SESSIONS;i++) if(jobs[i]>0) {
        pid_t w;
        do w=waitpid(jobs[i],NULL,WNOHANG); while(w<0 && errno==EINTR);
        if(w==jobs[i] || (w<0 && errno==ECHILD)) jobs[i]=0;
    }
}
static int publish(const ftp_env *e,const char *path,const char *self,int busy) {
    char ip[INET_ADDRSTRLEN], buf[512];
    if(!inet_ntop(AF_INET,&e->addr,ip,sizeof ip)) return -1;
    snprintf(buf,sizeof buf,"%stone=%s\nvalue=%s\ndetail=%s://%s:%d | %s\nshort=%s\ntag=%s\n",
        self,busy?"amber":"green",busy?"Paused: card busy":"Ready",e->ftps?"ftps":"ftp",ip,e->port,
        !strcmp(e->password,"tinkerglass")?"Change default password!":"Trusted LAN only",busy?"Paused":"On",e->ftps?"FTPS":"FTP");
    return tg_status_store(path,buf);
}
static int inactive(const char *path,const char *reason) {
    char msg[256]; snprintf(msg,sizeof msg,"tone=red\nvalue=Off\ndetail=%s\nshort=Off\n",reason);
    (void)tg_status_store(path,msg); fprintf(stderr,"tgftp: %s\n",reason); return 1;
}
static int fname(char out[480],const char *run,const char *name) {
    return snprintf(out,480,"%s/%s",run,name)<480;
}
static void reject(int c,const char *msg) { (void)send(c,msg,strlen(msg),MSG_DONTWAIT); close(c); }
int main(int argc,char **argv) {
    if(argc==2 && !strcmp(argv[1],"--version")) {
        puts("TinkerGlass FTP 0.2.2 | AGPL-3.0-or-later | toolya — https://toolya.dev"); return 0;
    }
    if(argc!=2 || (strcmp(argv[1],"run") && strcmp(argv[1],"toggle"))) {
        fputs("usage: tgftp {run|toggle|--version}\n",stderr); return 2;
    }
    const char *run=getenv("TG_RUN_DIR"),*base=getenv("TG_RUN_ROOT");
    if(!run || !*run) return 2;
    if(!base || !*base) base=TG_PATH_RUN;
    char status[480],state[480],marker[480],lock[480],self[96],req[96];
    if(!fname(status,run,"status") || !fname(state,run,"ftp.state") ||
       !fname(marker,run,"ftp.stop") || !fname(lock,run,"ftp.lock")) return 2;
    umask(0077);
    int lk=open(lock,O_CREAT|O_RDWR|O_CLOEXEC|O_NOFOLLOW,0600);
    if(lk<0) return 1;
    if(flock(lk,LOCK_EX|LOCK_NB)) {
        int ok=errno==EWOULDBLOCK && !strcmp(argv[1],"toggle") &&
            !tg_status_read(state,req,sizeof req) && !tg_status_store(marker,req);
        close(lk); return ok?0:1;
    }
    struct sigaction sa={0}; sigemptyset(&sa.sa_mask); sa.sa_handler=stop;
    sigaction(SIGTERM,&sa,NULL); sigaction(SIGINT,&sa,NULL); sigaction(SIGHUP,&sa,NULL);
    signal(SIGPIPE,SIG_IGN);
    unlink(state); unlink(status); unlink(marker);
    ftp_env e={.card="/mnt/media_rw/sdcard0",.proc="/proc",.port=FTP_PORT,.root=-1};
#ifdef FTP_FIXTURE
    e.card=getenv("FTP_TEST_CARD"); e.proc=getenv("FTP_TEST_PROC");
    const char *p=getenv("FTP_TEST_PORT"); if(!e.card || !e.proc || !p) return 2;
    e.port=atoi(p); if(e.port<=0 || e.port>65535) return 2;
#endif
    if(snprintf(e.network,sizeof e.network,"%s/network/network.state",base)>=(int)sizeof e.network) return 2;
    if(!ftp_link(&e)) return inactive(status,"Enable Network on a private IPv4 Wi-Fi link first");
    if((e.root=ftp_root(e.card,&e.identity))<0) return inactive(status,"Insert a mounted SD card with a DCIM directory");
    if(ftp_config(&e,getenv("TG_CONFIG_FILE")))return inactive(status,"Invalid FTP settings; check credentials, security and consent");
    if(!e.allow_default_password && !strcmp(e.password,"tinkerglass"))
        return inactive(status,"Change FTP password or enable Allow default password");
    ftp_identity tls_id;
    if(e.ftps){
        if(ftp_identity_load(&tls_id,getenv("TG_DATA_DIR"),run)){
            ftp_identity_free(&tls_id);return inactive(status,"FTPS identity unavailable or unsafe; no plaintext fallback");
        }
        e.identity_tls=&tls_id;
    }
    int server=ftp_listen(e.addr,e.port,FTP_SESSIONS);
    if(server<0) return inactive(status,"Cannot listen on the Network address and FTP port");
    tg_status_self(self,sizeof self);
    if(tg_status_store(state,self)) return inactive(status,"Cannot publish switch state");
    int busy=-1,failed=0; long long check=0,window=0; unsigned admitted=0;
    pid_t jobs[FTP_SESSIONS]={0}; pid_t supervisor=getpid();
    while(!stopping) {
        reap(jobs,0);
        if(!tg_status_read(marker,req,sizeof req) && !strcmp(req,self)) break;
        unsigned active=0; for(int i=0;i<FTP_SESSIONS;i++) active+=jobs[i]!=0;
        long long now=millis(); if(now<0){failed=1;break;}
        if(now>=check) {
            int g=ftp_guard(&e); if(g<0) break;
            if(g && active) reap(jobs,1);
            if(g!=busy && publish(&e,status,self,g)){failed=1;break;}
            busy=g;
            check=now+((active || busy)?350:2000);
        }
        struct pollfd pf={.fd=server,.events=POLLIN}; int ready=poll(&pf,1,250);
        if(ready<0 && errno!=EINTR){failed=1;break;}
        if(ready<=0 || !(pf.revents&POLLIN))continue;
        struct sockaddr_in addr={0}; socklen_t len=sizeof addr;
        int c=accept(server,(struct sockaddr *)&addr,&len); if(c<0) continue;
        if(addr.sin_family!=AF_INET || (addr.sin_addr.s_addr&e.mask.s_addr)!=(e.addr.s_addr&e.mask.s_addr)) {
            close(c);continue;
        }
        if(busy){reject(c,"421 Card busy. Reconnect after recording finishes.\r\n");continue;}
        int slot=0; while(slot<FTP_SESSIONS && jobs[slot]) ++slot;
        if(now-window>=1000){window=now;admitted=0;}
        if(slot==FTP_SESSIONS || admitted>=10){reject(c,"421 Too many connections. Retry later.\r\n");continue;}
        admitted++;
        if(!active && check>now+350) check=now+350;
        pid_t child=fork();
        if(child==0) {
            signal(SIGTERM,SIG_DFL);signal(SIGINT,SIG_DFL);signal(SIGHUP,SIG_DFL);signal(SIGALRM,SIG_DFL);
#ifdef __linux__
            if(prctl(PR_SET_PDEATHSIG,SIGKILL) || getppid()!=supervisor) _exit(1);
#else
            (void)supervisor;
#endif
            close(server);close(lk);ftp_session(&e,c,addr.sin_addr);_exit(0);
        }
        if(child<0){reject(c,"421 No worker available.\r\n");continue;}
        jobs[slot]=child; close(c);
    }
    close(server);reap(jobs,1);close(e.root);if(e.ftps)ftp_identity_free(&tls_id);
    unlink(status);unlink(state);unlink(marker);close(lk); return failed;
}
