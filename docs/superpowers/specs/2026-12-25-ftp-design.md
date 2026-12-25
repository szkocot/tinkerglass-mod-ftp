# Read-only recording downloads

Manual standalone mod for Goggles 3, not a hook. Bind the Network mod's private Wi-Fi address only, allow passive FTP clients on that subnet, and match the data peer to the control peer. Expose read-only MP4/MOV inside removable DCIM, never the device filesystem. Pause on card writer/uncertainty; terminate on card/Network identity change. No boot install or device commands during development.

Up to five simultaneous control connections (four downloads plus browsing), streamed fixed-size buffers, resumable downloads and an independent supervisor. Intended clients include FileZilla, Cyberduck, curl and Python ftplib.

The approved credential design is two persistent mod settings: username and masked password, initially `tinkerglass:tinkerglass`, apply on restart. The hotspot may retain Network's default password. Both defaults are public and FTP is plaintext; recommend a trusted protected 5 GHz network and optionally distinct passwords. SFTP/FTPS are not part of this design. AirDrop is an HTTP alternative.

Provide host tests and a temporary hardware-trial checklist. Do not claim that polling descriptors covers every Android alias, that transfer cessation is instantaneous, or that host results establish goggles performance.
