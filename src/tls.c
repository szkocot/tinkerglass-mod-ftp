// SPDX-License-Identifier: AGPL-3.0-or-later
#include "tls.h"
#include "tg_status.h"
#include <mbedtls/net_sockets.h>
#include <mbedtls/error.h>
#include <mbedtls/platform_util.h>
#include <mbedtls/sha256.h>
#include <mbedtls/ecp.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define IDENTITY_FILE "ftps-identity.pem"
#define IDENTITY_MAX 4096
#define CERT_NAME "CN=tinkerglass-ftp.local"

/* The platform CSPRNG is the only seed. Never share DRBG state across forks. */
static int seed(mbedtls_entropy_context *entropy,mbedtls_ctr_drbg_context *rng) {
    mbedtls_entropy_init(entropy);
    mbedtls_ctr_drbg_init(rng);
    return mbedtls_ctr_drbg_seed(rng,mbedtls_entropy_func,entropy,NULL,0);
}
static int write_all(int fd,const void *buf,size_t len) {
    const char *p=buf;
    while(len) {
        ssize_t n=write(fd,p,len);
        if(n<0 && errno==EINTR)continue;
        if(n<=0)return -1;
        p+=n;len-=(size_t)n;
    }
    return 0;
}
static int create_identity(int dir) {
    mbedtls_entropy_context entropy;mbedtls_ctr_drbg_context rng;
    mbedtls_pk_context key;mbedtls_x509write_cert crt;
    unsigned char serial[16],pem[IDENTITY_MAX]={0},cert[2048]={0};
    int ok=0,fd=-1;
    char tmp[64];snprintf(tmp,sizeof tmp,".ftps-identity.%ld.tmp",(long)getpid());
    mbedtls_pk_init(&key);mbedtls_x509write_crt_init(&crt);
    if(seed(&entropy,&rng) ||
       mbedtls_pk_setup(&key,mbedtls_pk_info_from_type(MBEDTLS_PK_ECKEY)) ||
       mbedtls_ecp_gen_key(MBEDTLS_ECP_DP_SECP256R1,mbedtls_pk_ec(key),mbedtls_ctr_drbg_random,&rng) ||
       mbedtls_ctr_drbg_random(&rng,serial,sizeof serial))goto done;
    serial[0]=(serial[0]&0x7f)|1;
    unsigned char dns[]="tinkerglass-ftp.local";
    mbedtls_x509_san_list san={.node={.type=MBEDTLS_X509_SAN_DNS_NAME,
        .san.unstructured_name={.p=dns,.len=sizeof dns-1}},.next=NULL};
    mbedtls_x509write_crt_set_md_alg(&crt,MBEDTLS_MD_SHA256);
    mbedtls_x509write_crt_set_subject_key(&crt,&key);mbedtls_x509write_crt_set_issuer_key(&crt,&key);
    if(mbedtls_x509write_crt_set_serial_raw(&crt,serial,sizeof serial) ||
       mbedtls_x509write_crt_set_subject_name(&crt,CERT_NAME) || mbedtls_x509write_crt_set_issuer_name(&crt,CERT_NAME) ||
       mbedtls_x509write_crt_set_validity(&crt,"20240101000000","20361231235959") ||
       mbedtls_x509write_crt_set_subject_alternative_name(&crt,&san) ||
       mbedtls_x509write_crt_set_basic_constraints(&crt,0,-1) ||
       mbedtls_x509write_crt_set_key_usage(&crt,MBEDTLS_X509_KU_DIGITAL_SIGNATURE) ||
       mbedtls_pk_write_key_pem(&key,pem,sizeof pem) ||
       mbedtls_x509write_crt_pem(&crt,cert,sizeof cert,mbedtls_ctr_drbg_random,&rng))goto done;
    /* Atomic private, single-file identity. Never overwrite an existing one. */
    fd=openat(dir,tmp,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if(fd<0)goto done;
    ok=!write_all(fd,pem,strlen((char *)pem)) &&
       !write_all(fd,cert,strlen((char *)cert)) && !fsync(fd);
    if(close(fd))ok=0;
    fd=-1;
    if(ok && linkat(dir,tmp,dir,IDENTITY_FILE,0))ok=0;
    unlinkat(dir,tmp,0);
    if(ok && fsync(dir))ok=0;
done:
    if(fd>=0)close(fd);
    mbedtls_platform_zeroize(pem,sizeof pem);
    mbedtls_pk_free(&key);mbedtls_x509write_crt_free(&crt);
    mbedtls_ctr_drbg_free(&rng);mbedtls_entropy_free(&entropy);
    return ok?0:-1;
}
static int public_files(const ftp_identity *id,const char *run,const char *pem) {
    char f[480],fp[3*32],text[512];unsigned char digest[32];
    if(mbedtls_sha256(id->cert.raw.p,id->cert.raw.len,digest,0))return -1;
    for(size_t i=0;i<32;i++)snprintf(fp+i*3,i==31?3:4,i==31?"%02X":"%02X:",digest[i]);
    if(snprintf(f,sizeof f,"%s/ftps-cert.pem",run)>=(int)sizeof f || tg_status_store(f,pem))return -1;
    snprintf(text,sizeof text,"FTPS self-signed certificate SHA-256:\n%s\nVerify via trusted USB before trusting in the FTP client.\n",fp);
    if(snprintf(f,sizeof f,"%s/ftps-certificate.log",run)>=(int)sizeof f || tg_status_store(f,text))return -1;
    return 0;
}
int ftp_identity_load(ftp_identity *id,const char *dir,const char *run) {
    mbedtls_pk_init(&id->key);mbedtls_x509_crt_init(&id->cert);
    if(!dir || !*dir)return -1;
    int d=open(dir,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if(d<0)return -1;
    int fd=openat(d,IDENTITY_FILE,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if(fd<0 && errno==ENOENT) {
        if(!create_identity(d))fd=openat(d,IDENTITY_FILE,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    }
    close(d);if(fd<0)return -1;
    struct stat st;unsigned char buf[IDENTITY_MAX];
    size_t used=0;ssize_t n=0;int result=-1;
    if(fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_uid!=geteuid() || st.st_nlink!=1 ||
       (st.st_mode&0777)!=0600 || st.st_size<=0 || st.st_size>=(off_t)sizeof buf)goto done;
    while(used<sizeof buf) {
        n=read(fd,buf+used,sizeof buf-used);
        if(n<0 && errno==EINTR)continue;
        if(n<=0)break;
        used+=(size_t)n;
    }
    if(n!=0 || used>=sizeof buf || memchr(buf,0,used))goto done;
    buf[used]=0;
    char *cert=strstr((char *)buf,"-----BEGIN CERTIFICATE-----");
    if(!cert || cert==(char *)buf || !strstr(cert,"-----END CERTIFICATE-----"))goto done;
    char *end=strstr(cert,"-----END CERTIFICATE-----")+strlen("-----END CERTIFICATE-----");
    if(strcmp(end,"\n") && *end)goto done;
    if(mbedtls_x509_crt_parse(&id->cert,(unsigned char *)cert,strlen(cert)+1))goto done;
    mbedtls_entropy_context en;mbedtls_ctr_drbg_context rng;
    if(seed(&en,&rng)==0) {
        /* Isolate PEM key bytes from the certificate without ever exporting the key. */
        const char saved=*cert;*cert=0;
        int valid=mbedtls_pk_parse_key(&id->key,buf,strlen((char *)buf)+1,NULL,0,mbedtls_ctr_drbg_random,&rng)==0 &&
            mbedtls_pk_get_type(&id->key)==MBEDTLS_PK_ECKEY &&
            mbedtls_pk_check_pair(&id->cert.pk,&id->key,mbedtls_ctr_drbg_random,&rng)==0;
        *cert=saved;
        if(valid)result=public_files(id,run,cert);
    }
    mbedtls_ctr_drbg_free(&rng);mbedtls_entropy_free(&en);
done:
    close(fd);mbedtls_platform_zeroize(buf,sizeof buf);return result;
}
void ftp_identity_free(ftp_identity *id) {
    mbedtls_pk_free(&id->key);mbedtls_x509_crt_free(&id->cert);
}

/* One cache per authenticated control worker. No ticket, no client renegotiation.
 * A fresh full data handshake cannot replace the cache and must not receive bytes. */
static int cache_get(void *ctx,const unsigned char *sid,size_t len,mbedtls_ssl_session *session) {
    ftp_tls *t=ctx;
    if(!t->data)return 1;
    int rc=mbedtls_ssl_cache_get(&t->cache,sid,len,session);
    t->resumed=rc==0;return rc;
}
static int cache_set(void *ctx,const unsigned char *sid,size_t len,const mbedtls_ssl_session *session) {
    ftp_tls *t=ctx;
    if(t->data){t->resumed=0;return 1;}
    return mbedtls_ssl_cache_set(&t->cache,sid,len,session);
}
int ftp_tls_init(ftp_tls *t,ftp_identity *id) {
    memset(t,0,sizeof *t);
    mbedtls_ssl_config_init(&t->conf);mbedtls_ssl_cache_init(&t->cache);
    if(seed(&t->entropy,&t->rng) ||
       mbedtls_ssl_config_defaults(&t->conf,MBEDTLS_SSL_IS_SERVER,MBEDTLS_SSL_TRANSPORT_STREAM,MBEDTLS_SSL_PRESET_DEFAULT) ||
       mbedtls_ssl_conf_own_cert(&t->conf,&id->cert,&id->key))return -1;
    static const int suites[]={MBEDTLS_TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256,0};
    mbedtls_ssl_conf_ciphersuites(&t->conf,suites);
    mbedtls_ssl_conf_rng(&t->conf,mbedtls_ctr_drbg_random,&t->rng);
    mbedtls_ssl_conf_authmode(&t->conf,MBEDTLS_SSL_VERIFY_NONE);
    mbedtls_ssl_cache_set_max_entries(&t->cache,1);
    mbedtls_ssl_cache_set_timeout(&t->cache,FTP_SESSION_SEC);
    mbedtls_ssl_conf_session_cache(&t->conf,t,cache_get,cache_set);
    return 0;
}
void ftp_tls_free(ftp_tls *t) {
    mbedtls_ssl_config_free(&t->conf);mbedtls_ssl_cache_free(&t->cache);
    mbedtls_ctr_drbg_free(&t->rng);mbedtls_entropy_free(&t->entropy);
}
static int bio_send(void *ctx,const unsigned char *buf,size_t len) {
    int fd=*(int *)ctx;ssize_t n=send(fd,buf,len,0);
    if(n>=0)return (int)n;
    if(errno==EINTR)return MBEDTLS_ERR_SSL_WANT_WRITE;
    return MBEDTLS_ERR_NET_SEND_FAILED;
}
static int bio_recv(void *ctx,unsigned char *buf,size_t len) {
    int fd=*(int *)ctx;ssize_t n=recv(fd,buf,len,0);
    if(n>=0)return (int)n;
    if(errno==EINTR)return MBEDTLS_ERR_SSL_WANT_READ;
    return MBEDTLS_ERR_NET_RECV_FAILED;
}
int ftp_tls_begin(ftp_tls *tls,ftp_io *io,int data) {
    tls->data=data; tls->resumed=0;
    mbedtls_ssl_init(&io->ssl);
    if(mbedtls_ssl_setup(&io->ssl,&tls->conf))goto fail;
    mbedtls_ssl_set_bio(&io->ssl,&io->fd,bio_send,bio_recv,NULL);
    /* Bound each handshake independently of the session deadline. */
    struct timeval short_io={.tv_sec=10},normal={.tv_sec=FTP_IDLE_SEC};
    if(setsockopt(io->fd,SOL_SOCKET,SO_RCVTIMEO,&short_io,sizeof short_io) ||
       setsockopt(io->fd,SOL_SOCKET,SO_SNDTIMEO,&short_io,sizeof short_io))goto fail;
    /* Absolute worker deadline: a peer sending one byte at a time cannot keep a
     * handshake alive by repeatedly resetting SO_RCVTIMEO. */
    struct timespec begin,end;
    if(clock_gettime(CLOCK_MONOTONIC,&begin))goto fail;
    unsigned left=alarm(0);
    if(!left)goto fail;  /* all handshakes are inside a bounded worker */
    alarm(left<15?left:15);
    int rc;
    do rc=mbedtls_ssl_handshake(&io->ssl);while(rc==MBEDTLS_ERR_SSL_WANT_READ||rc==MBEDTLS_ERR_SSL_WANT_WRITE);
    if(clock_gettime(CLOCK_MONOTONIC,&end))goto fail;
    unsigned spent=(unsigned)(end.tv_sec-begin.tv_sec)+1;
    alarm(left>spent?left-spent:1);
    if(rc || (data && !tls->resumed))goto fail;
    if(setsockopt(io->fd,SOL_SOCKET,SO_RCVTIMEO,&normal,sizeof normal) ||
       setsockopt(io->fd,SOL_SOCKET,SO_SNDTIMEO,&normal,sizeof normal))goto fail;
    io->secure=1;return 0;
fail:
    mbedtls_ssl_free(&io->ssl);return -1;
}
int ftp_io_write(ftp_io *io,const void *buf,size_t len) {
    const unsigned char *p=buf;
    while(len) {
        ssize_t n;
        if(io->secure) {
            n=mbedtls_ssl_write(&io->ssl,p,len>16384?16384:len);
            if(n==MBEDTLS_ERR_SSL_WANT_READ||n==MBEDTLS_ERR_SSL_WANT_WRITE)continue;
        } else {
            n=send(io->fd,p,len,0);if(n<0 && errno==EINTR)continue;
        }
        if(n<=0)return 0;
        p+=n;len-=(size_t)n;
    }
    return 1;
}
int ftp_io_getc(ftp_io *io) {
    unsigned char c;int rc;
    if(io->secure) {
        do rc=mbedtls_ssl_read(&io->ssl,&c,1);while(rc==MBEDTLS_ERR_SSL_WANT_READ||rc==MBEDTLS_ERR_SSL_WANT_WRITE);
    } else {
        do rc=(int)recv(io->fd,&c,1,0);while(rc<0&&errno==EINTR);
    }
    return rc==1?(int)c:EOF;
}
int ftp_io_finish(ftp_io *io,int clean) {
    int ok=1;
    if(io->secure) {
        if(clean) {
            int rc;
            do rc=mbedtls_ssl_close_notify(&io->ssl);while(rc==MBEDTLS_ERR_SSL_WANT_WRITE);
            ok=rc==0;
        }
        mbedtls_ssl_free(&io->ssl);
    }
    close(io->fd);io->fd=-1;io->secure=0;return ok;
}
