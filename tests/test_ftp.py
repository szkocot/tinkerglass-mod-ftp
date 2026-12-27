"""Exercise the actual foreground service against a synthetic card/network. No DJI hardware."""
import errno, ftplib, hashlib, io, os, pathlib, socket, ssl, subprocess, sys, tempfile, time, unittest
from concurrent.futures import ThreadPoolExecutor

BIN = sys.argv.pop()

class ResumingFTP(ftplib.FTP_TLS):
    # Python's generic FTP_TLS implementation does not request TLS reuse.
    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn=self.context.wrap_socket(conn, server_hostname=self.host,session=self.sock.session)
            assert conn.session_reused
        return conn,size
P = pathlib.Path
def wait(check, why, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check(): return
        time.sleep(.025)
    raise AssertionError(why)
class FTP(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = P(self.tmp.name)
        self.run = home/'run'/'ftp'; self.run.mkdir(parents=True)
        self.data = home/'data'; self.data.mkdir(mode=0o700)
        self.card = home/'card'; self.root = self.card/'DCIM'
        self.folder = self.root/'100MEDIA'; self.folder.mkdir(parents=True)
        self.movie = self.folder/'DJI_0001.MOV'
        self.payload = bytes(range(256))*1024
        self.movie.write_bytes(self.payload)
        self.proc = home/'proc'; holder = self.proc/'4242'; holder.mkdir(parents=True)
        (holder/'comm').write_text('network\n')
        (holder/'fd').mkdir()
        (holder/'stat').write_text('4242 (network) S ' + '0 '*18 + '12345 0\n')
        self.net = self.run.parent/'network'/'network.state'
        self.net.parent.mkdir(); self.up()
        self.port = 0
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0)); self.port=sock.getsockname()[1]
        self.env = dict(os.environ, TG_RUN_DIR=str(self.run), TG_RUN_ROOT=str(self.run.parent),
                        FTP_TEST_CARD=str(self.card), FTP_TEST_PROC=str(self.proc), FTP_TEST_PORT=str(self.port), TG_DATA_DIR=str(self.data))
        self.config=home/'ftp.conf'; self.env['TG_CONFIG_FILE']=str(self.config)
        self.user=self.pw='tinkerglass'
        self.config.write_text('allow_default_password=1\n')
        self.tls=False
        self.start()
    def up(self):
        self.net.write_text('state=up\nlink=wifi\ninterface=wlan0\nmode=join\naddress=127.0.0.1\npid=4242\nstart=12345\n')
    def start(self):
        self.sp = subprocess.Popen([BIN,'run'],env=self.env)
        self.addCleanup(self.end, self.sp)
        wait(lambda: self.sp.poll() is not None or (self.run/'status').exists(), 'no ready status')
        self.assertIsNone(self.sp.poll(), 'service refused fixture')
        self.assertIn('short=On',(self.run/'status').read_text())
    def end(self,sp):
        if sp.poll() is None: sp.terminate()
        sp.wait(timeout=5)
    def client(self,login=True):
        f=ResumingFTP(timeout=4,context=self.context()) if self.tls else ftplib.FTP(timeout=4)
        self.addCleanup(f.close); f.connect('127.0.0.1',self.port)
        if login:
            f.login(self.user,self.pw)
            if self.tls: f.prot_p()
        return f
    def context(self):
        # Trust the exported public certificate (obtained via trusted local path).
        context=ssl.create_default_context(cafile=str(self.run/'ftps-cert.pem'))
        context.check_hostname=False
        context.minimum_version=ssl.TLSVersion.TLSv1_2
        context.maximum_version=ssl.TLSVersion.TLSv1_2
        return context
    def tls_start(self):
        self.end(self.sp)
        self.config.write_text('security=ftps\nallow_default_password=1\n')
        self.tls=True
        self.start()
    def assert_start_refused(self, config, reason, *, no_config_env=False):
        if config is None:
            self.config.unlink(missing_ok=True)
        else:
            self.config.write_text(config)
        env = self.env.copy()
        if no_config_env:
            del env['TG_CONFIG_FILE']
        sp = subprocess.Popen([BIN,'toggle'],env=env,stderr=subprocess.PIPE,text=True)
        try:
            wait(lambda: sp.poll() is not None or (self.run/'ftp.state').exists(), 'no startup result')
            self.assertEqual(sp.poll(),1,'server did not refuse startup')
            _,err = sp.communicate(timeout=4)
            self.assertFalse((self.run/'ftp.state').exists())
            status = (self.run/'status').read_text()
            self.assertIn('short=Off',status)
            self.assertIn(reason,status)
            self.assertNotIn(self.pw,status+err)
            with self.assertRaises(OSError):
                socket.create_connection(('127.0.0.1',self.port),timeout=1).close()
            self.assertFalse((self.data/'ftps-identity.pem').exists())
        finally:
            self.end(sp)
            sp.stderr.close()
    def test_default_password_requires_consent_for_missing_or_old_config(self):
        self.end(self.sp)
        for config in (None, '', 'username=tinkerglass\npassword=tinkerglass\n',
                       'username=pilot\npassword=tinkerglass\n', 'security=ftps\n'):
            with self.subTest(config=config):
                self.assert_start_refused(config,'Allow default password')
        self.assert_start_refused(None,'Allow default password',no_config_env=True)
    def test_default_password_denied_for_explicit_false(self):
        self.end(self.sp)
        for mode in ('ftp','ftps'):
            with self.subTest(mode=mode):
                self.assert_start_refused(f'security={mode}\nallow_default_password=0\n','Allow default password')
    def test_malformed_consent_fails_closed(self):
        self.end(self.sp)
        for value in ('','true','on','-1','2','01','1 ','1\nallow_default_password=1','0\nallow_default_password=1'):
            with self.subTest(value=value):
                self.assert_start_refused('allow_default_password='+value+'\n','Invalid FTP settings')
    def test_consent_persists_until_revoked_at_next_start(self):
        for _ in range(2):
            self.client().quit()
            self.end(self.sp)
            self.start()
        self.assertIn('Change default password!',(self.run/'status').read_text())
        self.config.write_text('allow_default_password=0\n')
        self.client().quit()  # as with other settings, not a live change
        self.end(self.sp)
        self.assert_start_refused('allow_default_password=0\n','Allow default password')
    def test_existing_custom_password_migration_without_consent(self):
        self.end(self.sp)
        self.pw='custom.p4ss!'
        for mode in ('ftp','ftps'):
            with self.subTest(mode=mode):
                self.tls=mode=='ftps'
                self.config.write_text(f'username={self.user}\npassword={self.pw}\nsecurity={mode}\n')
                self.start()
                self.assertNotIn(self.pw,(self.run/'status').read_text())
                self.client().quit()
                f=self.client(False)
                with self.assertRaises(ftplib.error_perm):
                    f.login(self.user,'tinkerglass')
                f.close()
                self.end(self.sp)
    def test_explicit_ftps_requires_authenticated_encrypted_control_and_data(self):
        self.tls_start()
        self.assertIn('short=On',(self.run/'status').read_text())
        f=ftplib.FTP(timeout=4); self.addCleanup(f.close); f.connect('127.0.0.1',self.port)
        for cmd in ('USER tinkerglass','PASS tinkerglass','PASV','RETR /100MEDIA/DJI_0001.MOV'):
            with self.assertRaises(ftplib.error_perm): f.sendcmd(cmd)
        f.quit()
        f=self.client(False); f.login(self.user,self.pw)
        with self.assertRaises(ftplib.error_perm): f.sendcmd('PASV')
        with self.assertRaises(ftplib.error_perm): f.sendcmd('PROT C')
        f.prot_p()
        for cmd in ('STOR x','DELE DJI_0001.MOV','PORT 127,0,0,1,7,0'):
            with self.assertRaises(ftplib.error_perm): f.sendcmd(cmd)
        with self.assertRaises(ftplib.error_perm): f.sendcmd('CCC')
        f.cwd('100MEDIA')
        buf=io.BytesIO(); f.retrbinary('RETR DJI_0001.MOV',buf.write,rest=901)
        self.assertEqual(buf.getvalue(),self.payload[901:])
        f.quit()
    def test_ftps_rejects_nonresumed_data_socket(self):
        self.tls_start()
        f=self.client(); f.cwd('100MEDIA')
        host,port=f.makepasv()
        with socket.create_connection((host,port),timeout=4) as raw:
            f.putcmd('RETR DJI_0001.MOV'); f.getresp()
            # Same IP and a valid new TLS connection is NOT the authenticated control session.
            with self.context().wrap_socket(raw,server_hostname='127.0.0.1') as tls:
                self.assertFalse(tls.session_reused)
                self.assertEqual(tls.recv(1),b'')
        with self.assertRaises(ftplib.Error): f.voidresp()
    def test_ftps_rejects_plain_and_other_worker_data(self):
        self.tls_start()
        ctx=self.context()
        f=ResumingFTP(timeout=4,context=ctx); self.addCleanup(f.close); f.connect('127.0.0.1',self.port); f.login(self.user,self.pw); f.prot_p()
        other=ResumingFTP(timeout=4,context=ctx); self.addCleanup(other.close); other.connect('127.0.0.1',self.port); other.login(self.user,self.pw); other.prot_p()
        host,port=f.makepasv()
        with socket.create_connection((host,port),timeout=4) as raw:
            f.putcmd('RETR /100MEDIA/DJI_0001.MOV'); f.getresp()
            # Even a legitimate authenticated TLS session from another worker is not this session.
            with ctx.wrap_socket(raw,server_hostname='127.0.0.1',session=other.sock.session) as tls:
                self.assertFalse(tls.session_reused); self.assertEqual(tls.recv(1),b'')
        with self.assertRaises(ftplib.Error): f.voidresp()
        host,port=f.makepasv()
        with socket.create_connection((host,port),timeout=4) as raw:
            f.putcmd('RETR /100MEDIA/DJI_0001.MOV'); f.getresp()
            try:
                raw.sendall(b'not a TLS handshake\n'); raw.shutdown(socket.SHUT_WR)
            except OSError as exc:
                # The server may reject invalid TLS before shutdown reaches the socket.
                if exc.errno not in (errno.ENOTCONN,errno.ECONNRESET,errno.EPIPE): raise
            try: response=raw.recv(4096)
            except ConnectionResetError: response=b""
            self.assertNotIn(self.payload[:32],response)
        with self.assertRaises(ftplib.Error): f.voidresp()
        buf=io.BytesIO(); f.retrbinary('RETR /100MEDIA/DJI_0001.MOV',buf.write)
        self.assertEqual(buf.getvalue(),self.payload)
    def test_ftps_identity_unique_between_installations_and_no_plain_fallback(self):
        self.tls_start()
        first=(self.run/'ftps-cert.pem').read_text()
        self.end(self.sp)
        second_data=self.data.parent/'another_device'; second_data.mkdir(mode=0o700)
        self.env['TG_DATA_DIR']=str(second_data)
        self.start(); self.assertNotEqual(first,(self.run/'ftps-cert.pem').read_text())
        self.end(self.sp)
        key=second_data/'ftps-identity.pem'; key.write_text('broken')
        result=subprocess.run([BIN,'run'],env=self.env,timeout=4)
        self.assertNotEqual(result.returncode,0)
        with self.assertRaises(OSError): self.client(False)
    def test_ftps_identity(self):
        self.tls_start()
        cert=(self.run/'ftps-cert.pem').read_text()
        key=self.data/'ftps-identity.pem'
        self.assertEqual(key.stat().st_mode & 0o777,0o600)
        self.assertNotIn('PRIVATE KEY',cert)
        sha=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert)).hexdigest().upper()
        self.assertIn(sha,(self.run/'ftps-certificate.log').read_text().replace(':','').upper())
        # Default trust store must reject the self-signed peer.
        f=ftplib.FTP_TLS(timeout=4,context=ssl.create_default_context()); self.addCleanup(f.close)
        f.connect('127.0.0.1',self.port)
        with self.assertRaises(ssl.SSLCertVerificationError): f.auth()
        self.end(self.sp); self.start(); self.assertEqual(cert,(self.run/'ftps-cert.pem').read_text())
        self.end(self.sp)
        key.chmod(0o644)
        result=subprocess.run([BIN,'run'],env=self.env,timeout=4)
        self.assertNotEqual(result.returncode,0)
        self.assertFalse((self.run/'ftp.state').exists())
    def test_ftps_curl_and_parallel(self):
        self.tls_start()
        config=f'user = "{self.user}:{self.pw}"\n'
        r=subprocess.run(['curl','-q','--noproxy','*','--max-time','10','-fsS','--ssl-reqd',
            '--cacert',str(self.run/'ftps-cert.pem'),'--resolve',f'tinkerglass-ftp.local:{self.port}:127.0.0.1',
            '--config','-',f'ftp://tinkerglass-ftp.local:{self.port}/100MEDIA/DJI_0001.MOV'],
            input=config.encode(),capture_output=True)
        self.assertEqual(r.returncode,0,r.stderr); self.assertEqual(r.stdout,self.payload)
        self.test_four_parallel_transfers()
    def test_ftps_writer_disconnect(self):
        self.tls_start()
        self.test_writer_stops_active_read()

    def test_clients_and_resume(self):
        f=self.client(); self.assertEqual(f.pwd(),'/')
        self.assertEqual(f.nlst(),['100MEDIA'])
        f.cwd('100MEDIA')
        self.assertEqual(dict(f.mlsd())['DJI_0001.MOV']['type'],'file')
        lines=[]; f.dir(lines.append); self.assertIn('DJI_0001.MOV',lines[0])
        self.assertEqual(f.size('DJI_0001.MOV'), len(self.payload))
        self.assertRegex(f.sendcmd('MDTM DJI_0001.MOV'),r'^213 \d{14}$')
        buf=io.BytesIO(); f.retrbinary('RETR DJI_0001.MOV',buf.write,rest=901)
        self.assertEqual(buf.getvalue(),self.payload[901:])
        f.cwd('..'); self.assertEqual(f.pwd(),'/'); f.quit()
        # curl uses EPSV; ftplib above uses PASV on IPv4. Credentials via stdin, not argv.
        config=f'user = "{self.user}:{self.pw}"\n'
        r=subprocess.run(['curl','-q','--noproxy','*','--max-time','5','-fsS','--config','-',
            f'ftp://127.0.0.1:{self.port}/100MEDIA/DJI_0001.MOV'],input=config.encode(),capture_output=True)
        self.assertEqual(r.returncode,0,r.stderr); self.assertEqual(r.stdout,self.payload)
    def test_restricted_files_and_protocol(self):
        outside=self.card/'outside.mp4'; outside.write_bytes(b'private')
        for n in ('log.txt','.hidden.mp4'): (self.folder/n).write_bytes(b'ignored')
        (self.folder/'link.mp4').symlink_to(outside)
        (self.root/'badfolder').symlink_to(self.card)
        os.mkfifo(self.folder/'fifo.mp4'); os.link(outside,self.folder/'hardlink.mp4')
        f=self.client(False)
        for cmd in ('PWD','CWD 100MEDIA','SIZE /100MEDIA/DJI_0001.MOV','PASV'):
            with self.assertRaises(ftplib.error_perm): f.sendcmd(cmd)
        with self.assertRaises(ftplib.error_perm): f.login('anonymous','anonymous')
        f.login(self.user,self.pw); f.cwd('/100MEDIA')
        self.assertEqual(f.nlst(),['DJI_0001.MOV'])
        for cmd in ('STOR x','DELE DJI_0001.MOV','RMD /100MEDIA','RNFR DJI_0001.MOV','PORT 127,0,0,1,7,0',
                    'SIZE link.mp4','SIZE hardlink.mp4','SIZE fifo.mp4','SIZE ../../outside.mp4','CWD /badfolder','REST -1'):
            with self.subTest(cmd=cmd), self.assertRaises(ftplib.error_perm): f.sendcmd(cmd)
        self.assertEqual(self.movie.read_bytes(),self.payload)
    def writer(self):
        p=self.proc/'5252'; (p/'fdinfo').mkdir(parents=True); (p/'fd').mkdir()
        (p/'fd'/'4').symlink_to(self.movie); (p/'fdinfo'/'4').write_text('flags:\t0100001\n')
    def test_writer_stops_active_read(self):
        with self.movie.open('ab') as stream: stream.truncate(128*1024*1024)
        streams=[]
        for _ in range(4):
            f=self.client(); data=f.transfercmd('RETR /100MEDIA/DJI_0001.MOV')
            self.addCleanup(data.close); streams.append(data)
        self.writer(); wait(lambda:'Paused' in (self.run/'status').read_text(), 'writer not detected')
        for data in streams:
            n=0
            try:
                while chunk:=data.recv(65536): n+=len(chunk)
            except (ConnectionResetError, ssl.SSLError): pass
            self.assertLess(n,128*1024*1024)
        with self.assertRaises(ftplib.error_temp): self.client(False)
        (self.proc/'5252'/'fd'/'4').unlink()
        wait(lambda:'Paused' not in (self.run/'status').read_text(),'not resumed')
        self.assertEqual(self.client().size('/100MEDIA/DJI_0001.MOV'),128*1024*1024)
    def test_link_dies_and_new_settings_apply_next_start(self):
        old=self.pw; f=self.client(); self.net.unlink(); self.sp.wait(timeout=4)
        self.assertFalse((self.run/'status').exists())
        with self.assertRaises((OSError, EOFError,ftplib.Error)): f.voidcmd('NOOP')
        self.user='pilot_new'; self.pw='custom.p4ss!'; self.config.write_text(f'username={self.user}\npassword={self.pw}\n'); self.up(); self.start()
        self.assertNotIn(self.pw,(self.run/'status').read_text()); self.client()
        f=self.client(False)
        with self.assertRaises(ftplib.error_perm): f.login('tinkerglass',old)
    def test_configuration_and_switch(self):
        f=self.client(); self.config.write_text('username=Alice\npassword=unsafe\n')
        self.assertEqual(self.client().pwd(),'/') # edits never silently rotate a live service
        subprocess.run([BIN,'toggle'],env=self.env,check=True)
        self.sp.wait(timeout=4)
        self.assertFalse((self.run/'ftp.state').exists())
        for bad in ('username=\n','username=alice;touch x\n','password=\n','password=abc\n','password='+('x'*100)+'\n','password=valid_123\npassword=valid_456\n','security=bogus\n','security=ftp\nsecurity=ftps\n'):
            self.config.write_text(bad)
            result=subprocess.run([BIN,'toggle'],env=self.env,capture_output=True,timeout=4)
            self.assertNotEqual(result.returncode,0)
            self.assertFalse((self.run/'ftp.state').exists())
            with self.assertRaises(OSError): self.client(False)
    def test_four_parallel_transfers(self):
        size=int(os.environ.get('FTP_BENCH_MIB','8'))*1048576
        block=bytes(range(256))*4096
        files=[]; expected=[]; readers=[]
        for i in range(4):
            path=self.folder/f'parallel_{i}.MP4'; files.append(path)
            h=hashlib.sha256()
            with path.open('wb') as out:
                for _ in range(size//len(block)):
                    chunk=bytes([i])+block[1:]; out.write(chunk); h.update(chunk)
            expected.append(h.hexdigest())
        # Keep all four data sockets open before draining any; the fifth browses.
        t=time.monotonic()
        for path in files:
            f=self.client(); ds=f.transfercmd('RETR /100MEDIA/'+path.name)
            readers.append((f,ds)); self.addCleanup(ds.close)
        browse=self.client(); self.assertIn(files[-1].name,browse.nlst('/100MEDIA'))
        with self.assertRaises(ftplib.error_temp): self.client(False)
        def drain(pair):
            f,ds=pair; h=hashlib.sha256()
            while chunk:=ds.recv(262144): h.update(chunk)
            ds.close(); f.voidresp(); return h.hexdigest()
        if 'FTP_BENCH_MIB' in os.environ:
            pids=subprocess.check_output(['pgrep','-P',str(self.sp.pid)],text=True).split()+[str(self.sp.pid)]
            rss=subprocess.check_output(['ps','-o','rss=','-p',','.join(pids)],text=True)
            print(f'{"FTPS" if self.tls else "FTP"} process-tree RSS snapshot: {sum(map(int,rss.split()))} KiB (shared pages counted per process)')
        with ThreadPoolExecutor(4) as pool: actual=list(pool.map(drain,readers))
        self.assertEqual(actual,expected)
        if 'FTP_BENCH_MIB' in os.environ:
            dt=time.monotonic()-t; print(f'{"FTPS" if self.tls else "FTP"}: 4 x {size//1048576} MiB in {dt:.3f}s: {size*4/1048576/dt:.1f} MiB/s aggregate (loopback, connect + browse + download + SHA-256)')
    def test_holder_identity_must_not_change(self):
        f=self.client()
        (self.proc/'4242'/'stat').write_text('4242 (network) S ' + '0 '*18 + '99999 0\n')
        self.sp.wait(timeout=4)
        with self.assertRaises((OSError, EOFError,ftplib.Error)): f.voidcmd('NOOP')
    def test_unknown_writer_mode_pauses(self):
        self.writer(); (self.proc/'5252'/'fdinfo'/'4').write_text('flags: ???\n')
        wait(lambda:'Paused' in (self.run/'status').read_text(), 'missing fdinfo must fail closed')
        with self.assertRaises(ftplib.error_temp): self.client(False)
    def test_card_replaced(self):
        self.root.rename(self.card/'old'); self.root.mkdir(); self.sp.wait(timeout=4)
        self.assertFalse((self.run/'status').exists())
if __name__=='__main__': unittest.main(verbosity=2)
