"""Verify the exact ZIP someone would select in TinkerGlass (never touches a device)."""
import hashlib,json,pathlib,struct,sys,zipfile
project=pathlib.Path(__file__).resolve().parents[1]
pre="mods/ftp/"
expected={pre+"bin/tgftp",*(pre+"assets/"+n for n in ("LICENSE","NOTICE","THIRD-PARTY-NOTICES","LICENSE.mbedtls"))}
with zipfile.ZipFile(sys.argv[1]) as z:
    names=z.namelist()
    assert len(set(names))==len(names) and set(names)=={"release.json",*("files/"+n for n in expected)}
    meta=json.loads(z.read("release.json"))
    manifest=json.loads((project/"mod.json").read_text())
    assert meta["schema"]==1 and meta["sdk"]=="1.1.0" and meta["manifest"]==manifest
    assert {e["path"] for e in meta["files"]}==expected
    for e in meta["files"]:
        raw=z.read("files/"+e["path"])
        assert len(raw)==e["size"] and hashlib.sha256(raw).hexdigest()==e["sha256"]
        if e["path"].endswith("/tgftp"):
            # ELF64 little-endian AArch64 ET_DYN (Android PIE), no test path overrides.
            assert raw[:6]==b"\x7fELF\x02\x01" and struct.unpack_from("<HH",raw,16)==(3,183)
            assert b"FTP_TEST_" not in raw and b"toolya" in raw and e["mode"]=="0755"
            print(f"Android AArch64 PIE: {len(raw)} bytes")
        else:
            name=e["path"].split("/")[-1]
            source=project/("vendor/mbedtls/LICENSE.mbedtls" if name=="LICENSE.mbedtls" else name)
            assert raw==source.read_bytes() and e["mode"]=="0644"
print(f"Verified package, {len(names)} entries; SHA-256: {hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest()}")
