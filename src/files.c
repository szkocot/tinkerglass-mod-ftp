// SPDX-License-Identifier: AGPL-3.0-or-later
#include "ftp.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <unistd.h>

static const int rodir = O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK;
/* Open both boundary directories without following links and pin the filesystem. */
int ftp_root(const char *card, struct stat *identity) {
    int mount = open(card, rodir);
    if (mount < 0) return -1;
    struct stat a, parent;
    int ok = !fstat(mount, &a) && !fstatat(mount,"..",&parent,0);
#ifndef FTP_FIXTURE
    if (ok && a.st_dev == parent.st_dev) ok = 0; /* bare internal mountpoint */
#endif
    int fd = ok ? openat(mount, "DCIM", rodir) : -1;
    close(mount);
    if (fd >= 0 && (fstat(fd,identity) || identity->st_dev != a.st_dev)) { close(fd); return -1; }
    return fd;
}

int ftp_visible(const char *name) {
    if (!name || !*name || *name == '.' || strlen(name)>240) return 0;
    for (const unsigned char *p=(const unsigned char *)name; *p; ++p)
        if (*p<32 || *p==127 || *p=='/' || *p=='\\' || *p=='"') return 0;
    return 1;
}
int ftp_movie(const char *name) {
    const char *ext=strrchr(name,'.');
    return ext && (!strcasecmp(ext,".mp4") || !strcasecmp(ext,".mov"));
}
/* cwd and result are absolute only in the virtual namespace, never OS paths. */
int ftp_path(const char *cwd,const char *arg,char out[FTP_PATH]) {
    if (!arg || strlen(arg)>=FTP_PATH) return -1;
    if (*arg=='/') strcpy(out,"/"); else snprintf(out,FTP_PATH,"%s",cwd);
    char copy[FTP_PATH]; strcpy(copy,arg);
    char *save=NULL;
    for (char *s=strtok_r(copy,"/",&save); s; s=strtok_r(NULL,"/",&save)) {
        if (!strcmp(s,".")) continue;
        if (!strcmp(s,"..")) {
            if (!strcmp(out,"/")) return -1;
            char *p=strrchr(out,'/'); if(p==out) out[1]=0; else *p=0;
        } else {
            if (!ftp_visible(s)) return -1;
            size_t len=strlen(out), n=strlen(s); int slash=len>1;
            if (len+slash+n>=FTP_PATH) return -1;
            if(slash) out[len++]='/';
            memcpy(out+len,s,n+1);
            int depth=0; for(char *p=out;*p;p++) depth+=*p=='/';
            if(depth>FTP_DEPTH) return -1;
        }
    }
    return 0;
}
int ftp_open(int root,const char *path,int directory,struct stat *st) {
    struct stat base;
    if (!path || *path!='/' || strlen(path)>=FTP_PATH || fstat(root,&base)) return -1;
    int at=openat(root,".",rodir); if(at<0) return -1;
    if (!strcmp(path,"/")) { if(directory && !fstat(at,st)) return at; close(at);return -1; }
    char copy[FTP_PATH]; strcpy(copy,path+1);
    char *rest=copy,*s;
    while ((s=strsep(&rest,"/"))) {
        int dir=rest!=NULL || directory;
        if(!ftp_visible(s) || (!dir && !ftp_movie(s))) { close(at);return -1; }
        /* Never open a special file, even with NONBLOCK; recheck opened inode. */
        struct stat expect;
        if(fstatat(at,s,&expect,AT_SYMLINK_NOFOLLOW) || expect.st_dev!=base.st_dev ||
            (dir ? !S_ISDIR(expect.st_mode) : (!S_ISREG(expect.st_mode)||expect.st_nlink!=1))) {close(at);return -1;}
        int next=openat(at,s,dir ? rodir : (O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC));
        close(at);
        if(next<0) return -1;
        if(fstat(next,st) || st->st_dev!=base.st_dev || st->st_ino!=expect.st_ino ||
            (dir ? !S_ISDIR(st->st_mode) : (!S_ISREG(st->st_mode)||st->st_nlink!=1))) {close(next);return -1;}
        at=next;
    }
    return at;
}
