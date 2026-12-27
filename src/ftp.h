// SPDX-License-Identifier: AGPL-3.0-or-later
#ifndef TG_FTP_H
#define TG_FTP_H
#include <netinet/in.h>
#include <stddef.h>
#include <sys/stat.h>
#include <sys/types.h>

enum { FTP_PORT = 47821, FTP_PATH = 768, FTP_DEPTH = 6, FTP_SESSIONS = 5,
       FTP_IDLE_SEC = 45, FTP_SESSION_SEC = 1800, FTP_LIST_MAX = 4096 };
typedef struct {
    const char *card, *proc;
    char network[512];
    int root, port, ftps, allow_default_password;
    struct ftp_identity *identity_tls;
    struct in_addr addr, mask;
    long holder;
    unsigned long long birth;
    struct stat identity;
    char user[33], password[96];
} ftp_env;
int ftp_config(ftp_env *e,const char *path);
int ftp_password(const char *arg,const char *expected);
int ftp_root(const char *card, struct stat *identity);
int ftp_path(const char *cwd, const char *arg, char out[FTP_PATH]);
int ftp_open(int root, const char *path, int directory, struct stat *st);
int ftp_visible(const char *name);
int ftp_movie(const char *name);
int ftp_link(ftp_env *e);
int ftp_guard(ftp_env *e); /* -1 stop, 1 writer/unknown, 0 serve */
int ftp_listen(struct in_addr addr, int port, int backlog);
void ftp_session(const ftp_env *env, int control, struct in_addr peer);
#endif
