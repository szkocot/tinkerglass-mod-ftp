// SPDX-License-Identifier: AGPL-3.0-or-later
#include "ftp.h"
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <unistd.h>

/* TG_CONFIG_FILE is a local key=value file, not shell syntax. Missing settings
 * inherit the manifest defaults. Present-but-invalid values fail closed. */
int ftp_config(ftp_env *e,const char *path) {
    strcpy(e->user,"tinkerglass"); strcpy(e->password,"tinkerglass");
    e->allow_default_password=0;
    if(!path || !*path) return 0;
    int fd=open(path,O_RDONLY|O_NONBLOCK|O_NOFOLLOW|O_CLOEXEC);
    if(fd<0) return errno==ENOENT?0:-1;
    struct stat st; char data[4097];
    if(fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_size>4096) {close(fd);return -1;}
    size_t used=0;ssize_t n;
    while(used<sizeof data && (n=read(fd,data+used,sizeof data-used))!=0) {
        if(n<0){if(errno==EINTR)continue;close(fd);return -1;} used+=(size_t)n;
    }
    close(fd);if(used>=sizeof data || memchr(data,0,used))return -1; data[used]=0;
    unsigned seen=0; char *next=data,*line;
    while((line=strsep(&next,"\n"))) {
        size_t len=strlen(line); if(len && line[len-1]=='\r')line[--len]=0;
        if(!len || *line=='#')continue;
        char *v=strchr(line,'='); if(!v)return -1; *v++=0;
        /* The platform stores bool settings as 0/1. Only a single, exact
         * affirmative value grants consent; missing is false. */
        if(!strcmp(line,"allow_default_password")) {
            if(seen&8U)return -1;
            seen|=8U;
            if(strcmp(v,"0")&&strcmp(v,"1"))return -1;
            e->allow_default_password=!strcmp(v,"1");continue;
        }
        if(!strcmp(line,"security")) {
            if(seen&4U)return -1;
            seen|=4U;
            if(strcmp(v,"ftp")&&strcmp(v,"ftps"))return -1;
            e->ftps=!strcmp(v,"ftps");continue;
        }
        int user=!strcmp(line,"username"); if(!user && strcmp(line,"password"))continue;
        unsigned bit=user?1U:2U; if(seen&bit)return -1;seen|=bit;
        size_t k=strlen(v);
        if(k<(user?1U:8U) || k>=(user?sizeof e->user:sizeof e->password))return -1;
        for(size_t i=0;i<k;i++){
            unsigned char c=(unsigned char)v[i];
            if(c<'!' || c>'~')return -1;
            if(user && !((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||c=='_'||c=='.'||c=='-'))return -1;
        }
        if(user && (!strcasecmp(v,"anonymous") || !strcasecmp(v,"ftp")))return -1;
        strcpy(user?e->user:e->password,v);
    }
    return 0;
}
int ftp_password(const char *arg,const char *expected) {
    unsigned char temp[96]={0}, ref[96]={0};size_t a=strlen(arg),n=strlen(expected);
    if(a>=sizeof temp || n>=sizeof ref)return 0;
    memcpy(temp,arg,a);memcpy(ref,expected,n);
    volatile unsigned diff=0;for(size_t i=0;i<sizeof temp;i++)diff|=temp[i]^ref[i];
    return diff==0;
}
