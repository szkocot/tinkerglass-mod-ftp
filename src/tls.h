// SPDX-License-Identifier: AGPL-3.0-or-later
#ifndef FTP_TLS_H
#define FTP_TLS_H
#include "ftp.h"
#include <mbedtls/ssl.h>
#include <mbedtls/ssl_cache.h>
#include <mbedtls/entropy.h>
#include <mbedtls/ctr_drbg.h>
#include <mbedtls/pk.h>
#include <mbedtls/x509_crt.h>

typedef struct ftp_identity {
    mbedtls_pk_context key;
    mbedtls_x509_crt cert;
} ftp_identity;

typedef struct {
    int fd, secure;
    mbedtls_ssl_context ssl;
} ftp_io;

typedef struct {
    mbedtls_ssl_config conf;
    mbedtls_ssl_cache_context cache;
    mbedtls_entropy_context entropy;
    mbedtls_ctr_drbg_context rng;
    int data, resumed;
} ftp_tls;

int ftp_identity_load(ftp_identity *id,const char *dir,const char *run);
void ftp_identity_free(ftp_identity *id);
int ftp_tls_init(ftp_tls *tls,ftp_identity *id);
void ftp_tls_free(ftp_tls *tls);
int ftp_tls_begin(ftp_tls *tls,ftp_io *io,int data);
int ftp_io_write(ftp_io *io,const void *buf,size_t len);
int ftp_io_getc(ftp_io *io);
int ftp_io_finish(ftp_io *io,int clean);
#endif
