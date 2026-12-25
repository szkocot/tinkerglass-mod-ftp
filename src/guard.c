// SPDX-License-Identifier: AGPL-3.0-or-later
#include "ftp.h"
#include "busy.h"
#include "tg_status.h"
#include <arpa/inet.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

/* Read one exact field from Network's atomically published state. */
static int field(const char *text,const char *key,char *out,size_t cap) {
    const size_t k=strlen(key);
    for(const char *p=text;*p;) {
        size_t n=strcspn(p,"\n");
        if(n>k && p[k]=='=' && !memcmp(p,key,k)) {
            if(n-k>=cap) return 0;
            memcpy(out,p+k+1,n-k-1); out[n-k-1]=0; return 1;
        }
        p+=n+!!p[n];
    }
    return 0;
}
int ftp_link(ftp_env *e) {
    char text[2048], tmp[128],addr[64],procpath[768], statline[1024]; tg_status id;
    if(tg_status_read(e->network,text,sizeof text) || strlen(text)==sizeof text-1 ||
       !field(text,"state",tmp,sizeof tmp) || strcmp(tmp,"up") ||
       !field(text,"link",tmp,sizeof tmp) || strcmp(tmp,"wifi") ||
       !field(text,"interface",tmp,sizeof tmp) || strcmp(tmp,"wlan0") ||
       !field(text,"address",addr,sizeof addr) || inet_pton(AF_INET,addr,&e->addr)!=1) return 0;
    tg_status_parse(text,&id); if(id.pid<2 || !id.start) return 0;
    snprintf(procpath,sizeof procpath,"%s/%ld/stat",e->proc,id.pid);
    if(tg_status_read(procpath,statline,sizeof statline) || !tg_status_alive(&id,statline)) return 0;
    snprintf(procpath,sizeof procpath,"%s/%ld/comm",e->proc,id.pid);
    if(tg_status_read(procpath,tmp,sizeof tmp) || (strcmp(tmp,"network") && strcmp(tmp,"network\n"))) return 0;
    e->holder=id.pid; e->birth=id.start;
#ifdef FTP_FIXTURE
    e->mask.s_addr=htonl(0xff000000); return ntohl(e->addr.s_addr)==0x7f000001;
#else
    uint32_t v=ntohl(e->addr.s_addr);
    if((v>>24)!=10 && (v>>20)!=0xac1 && (v>>16)!=0xc0a8) return 0;
    struct ifaddrs *ifs=NULL;
    if(getifaddrs(&ifs)) return 0;
    int ok=0;
    for(struct ifaddrs *p=ifs;p;p=p->ifa_next) {
        if(!p->ifa_addr || !p->ifa_netmask || p->ifa_addr->sa_family!=AF_INET ||
          !(p->ifa_flags&IFF_UP) || strcmp(p->ifa_name,"wlan0")) continue;
        const struct sockaddr_in *a=(const struct sockaddr_in *)p->ifa_addr;
        if(a->sin_addr.s_addr==e->addr.s_addr) {
            e->mask=((const struct sockaddr_in *)p->ifa_netmask)->sin_addr; ok=e->mask.s_addr!=0; break;
        }
    }
    freeifaddrs(ifs); return ok;
#endif
}
int ftp_guard(ftp_env *e) {
    ftp_env now=*e;
    if(!ftp_link(&now) || now.addr.s_addr!=e->addr.s_addr || now.mask.s_addr!=e->mask.s_addr ||
       now.holder!=e->holder || now.birth!=e->birth) return -1;
    struct stat s;
    int at=ftp_root(e->card,&s);
    if(at<0) return -1;
    close(at);
    if(s.st_dev!=e->identity.st_dev || s.st_ino!=e->identity.st_ino) return -1;
    return air_busy(e->proc,s.st_dev)!=0;
}
