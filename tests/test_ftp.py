"""Exercise the actual foreground service against a synthetic card/network. No DJI hardware."""
import ftplib, hashlib, io, os, pathlib, socket, subprocess, sys, tempfile, time, unittest
from concurrent.futures import ThreadPoolExecutor

BIN = sys.argv.pop()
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
        self.run = home/'run'/'szkocot_ftp'; self.run.mkdir(parents=True)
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
                        FTP_TEST_CARD=str(self.card), FTP_TEST_PROC=str(self.proc), FTP_TEST_PORT=str(self.port))
        self.config=home/'ftp.conf'; self.env['TG_CONFIG_FILE']=str(self.config)
        self.user=self.pw='tinkerglass'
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
        f=ftplib.FTP(timeout=4); self.addCleanup(f.close); f.connect('127.0.0.1',self.port)
        if login: f.login(self.user,self.pw)
        return f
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
            except ConnectionResetError: pass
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
        for bad in ('username=\n','username=alice;touch x\n','password=\n','password=abc\n','password='+('x'*100)+'\n','password=valid_123\npassword=valid_456\n'):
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
            print(f'Process-tree RSS snapshot: {sum(map(int,rss.split()))} KiB (shared pages counted per process)')
        with ThreadPoolExecutor(4) as pool: actual=list(pool.map(drain,readers))
        self.assertEqual(actual,expected)
        if 'FTP_BENCH_MIB' in os.environ:
            dt=time.monotonic()-t; print(f'4 x {size//1048576} MiB in {dt:.3f}s: {size*4/1048576/dt:.1f} MiB/s aggregate (loopback, connect + browse + download + SHA-256)')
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
