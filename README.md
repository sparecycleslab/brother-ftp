# brother-ftp: Brother "Scan to FTP" into a local folder

brother-ftp lets a Brother scanner or multifunction printer send scans with its built-in
**Scan to FTP** profile to an **Ubuntu** workstation. Finished scans appear in `~/Downloads`
(configurable). The receiving FTPS endpoint is built to be hard to misuse: it accepts uploads
from one device only, only over TLS, and only into a small, sandboxed RAM folder.

Version 1.0.0. Tested with a **Brother MFC-L3720CDW** on **Ubuntu 24.04** (vsftpd 3.0.5,
systemd 255, Python 3.12). Other Brother models that offer Scan to FTP with SSL/TLS, and other
systemd-based Debian or Ubuntu releases, are expected to work but have not been tested.

## Features

* **One new package:** `vsftpd`, from Ubuntu main. The tool `brother-ftp` uses only the Python 3
  standard library (Python 3.11 or newer, for `tomllib`); the mover is a POSIX `sh` script using coreutils.
* **One configuration file:** all settings live in one TOML file,
  `/etc/brother-scan-ftp/config.toml`. Every generated file (vsftpd configuration, PAM file,
  ufw rule, TLS certificate and the sandbox properties of the systemd units) is rendered from it.
* **Nothing runs unless you start it.** No unit file is installed and nothing starts at boot.
  `sudo brother-ftp start` mounts the RAM inbox and launches vsftpd and the mover as
  **transient**, sandboxed systemd units (`systemd-run`). `sudo brother-ftp stop`, or a reboot,
  removes all of it.
* **Upload only.** The FTP account can store files and nothing else: no download, no
  directory listing, no delete or rename, no active mode.
* **Layered access control:** ufw rule, a kernel-level IP filter of the systemd unit,
  `listen_address`, mandatory TLS with a private CA that the Brother verifies, and one
  allow-listed account. See [Security](#security).
* **Checked delivery:** the mover accepts only complete PDF, JPEG, TIFF and XPS files and
  delivers them as new files owned by you; everything else is kept aside and logged.
* **IP changes are handled** without DHCP reservations: a new address is accepted only if it is
  verified by the scanner's MAC address (see [IP changes](#ip-changes)).
* **Every system change is documented** in [PATHS.md](PATHS.md), with owner, mode, purpose and
  the command that removes it by hand.

## How it works

```
Brother (MAC verified) ──FTPS :21 + :50000-50009──▶ vsftpd on <server ip>
                                                     │ chroot /srv/scanftp/root
                                                     ▼
                                      inbox/ (tmpfs 512 MiB, noexec)
                                                     │ transient brother-scan-mover.path (inotify)
                                                     ▼
                     mover (runs as you, no network, sandboxed) ──▶ ~/Downloads

sudo brother-ftp start: IP check ─▶ mount tmpfs inbox ─▶ systemd-run mover ─▶ systemd-run vsftpd
sudo brother-ftp stop : stop vsftpd ─▶ let the mover drain ─▶ stop mover ─▶ park leftovers ─▶ umount
```

## Requirements

* Ubuntu (24.04 tested) or another Debian-based system with systemd and `apt`.
* `/usr/bin/python3` version 3.11 or newer, `openssl` and `iproute2`. `ufw` and `avahi-utils`
  (`avahi-resolve`) are used if they are installed.
* The scanner and the workstation on the same IPv4 LAN, with private addresses. DHCP
  reservations are not required.
* Administrator access to the Brother's web interface (Web Based Management).
* `sudo` rights on the workstation.

## Quick start

### 1. Configure (as your normal user)

```bash
cd brother-ftp                              # your copy of this repository
cp config.example.toml config.toml          # config.toml is ignored by git
$EDITOR config.toml                         # set [scanner] mac
./brother-ftp detect                        # writes the verified IPs and your login name into config.toml
./brother-ftp check                         # validate; reports example values still left
./brother-ftp render --out /tmp/bf-preview  # optional: review every generated file
```

* `mac`: the scanner's MAC address. It is shown in the Brother's web interface and on its
  Network Configuration Report; alternatively run `ip neigh` after pinging the scanner. A
  scanner IP is accepted only if it has this MAC address. You enter it yourself: it is the
  identity that every detected IP is checked against, so it is never learned automatically.
* `detect` finds the scanner (verified by MAC) and this PC's LAN IP and writes them into
  `config.toml` as `[scanner] ip` and `[server] ip`. While `[delivery] owner` is still the
  placeholder, it also sets it to your login name. It prints the changed lines, keeps the
  previous file as `config.toml.bak`, and writes the file with mode 0600. Only verified values
  are written; run it again if the scanner was asleep. `--no-write` only prints the values.
* `owner`: your login name. Scans are delivered as this user into `dest`.
* `interface`: leave it at `"auto"` unless `detect` asks you to choose.

### Where personal data is kept

All site-specific values (scanner MAC and IP, server IP and interface, host names in
`cert_names`, your login name and the destination folder) exist only in your `config.toml`
and, after `install`, in `/etc/brother-scan-ftp/config.toml`. The FTP password is stored only
as a hash in `/etc/shadow`, and keys and certificates only in `/etc/brother-scan-ftp/tls`. The
code, the templates, the tests and the documentation contain no such values, and `.gitignore`
excludes every local configuration (`*.toml` except `config.example.toml`), backups, keys and
certificates. It also excludes the files that `render` writes (`start-plan.sh` and the `etc/` and
`run/` trees) when the output directory lies inside the checkout. Files you add under other
names are not covered, so check `git status` before you commit.

### 2. Install (as root, once)

```bash
sudo ./brother-ftp install --dry-run        # show every change without making it
sudo ./brother-ftp install                  # install; prints the FTP password once; starts nothing
```

Write down the password. `install` copies your `config.toml` to
`/etc/brother-scan-ftp/config.toml`, which is the **source of truth** from then on. It also
copies the code to the root-owned directory `/usr/local/lib/brother-scan-ftp` and links it as
`/usr/local/sbin/brother-ftp`. From now on run **`sudo brother-ftp …`** (the installed copy), not
`sudo ./brother-ftp …`: root should not run code from a directory that your user can modify.
To install a changed or updated checkout, see [Updating](#updating).

### 3. Set up the Brother (once)

The details are in [Brother settings](#brother-settings). In short:

1. Import the CA certificate `/etc/brother-scan-ftp/tls/brother-import-ca.crt` under
   **Network > Security > CA Certificate**. The `tls` directory cannot be listed (mode 0711),
   so copy the file out by its exact path first: `cp /etc/brother-scan-ftp/tls/brother-import-ca.crt ~/`.
2. **Scan > Scan to FTP/SFTP/Network/SharePoint:** set a free profile to **FTP** and click **Submit**.
3. **Scan > Scan to FTP/SFTP/Network/SharePoint Profile:** configure that profile with
   **SSL/TLS = TLS (Explicit Mode)**, Verify Server Certificate on, **Store Directory `inbox`**,
   **Passive Mode On**, port 21, user `scanftp` and the password from step 2.

### 4. Scan

```bash
sudo brother-ftp start        # after every reboot
# scan on the Brother: Scan > FTP > your profile
sudo brother-ftp stop         # optional; waits for the last scan, then removes all runtime state
```

A scan appears in `dest` about `quiet_secs` (default 15 s) after its upload ends. Files that the
mover refuses are kept in `/srv/scanftp/rejected` and logged.

## Starting and stopping

brother-ftp deliberately installs **no persistent service**. The FTP endpoint exists only
between `sudo brother-ftp start` and `sudo brother-ftp stop` (or the next reboot), so there is
nothing to attack while you are not scanning. After every reboot, run `sudo brother-ftp start`
again before you scan. While it is stopped, the Brother reports a connection error and nothing
is stored on the PC.

```bash
sudo brother-ftp start                    # refuses if an IP changed (exit code 10)
sudo brother-ftp start --update-ip        # apply a verified IP change, then start
brother-ftp status                        # any time, no sudo needed
journalctl -f -u brother-scan-ftp -u brother-scan-mover   # follow uploads and deliveries
sudo brother-ftp stop
```

`start` first runs the same strict IP check as `update-ip`:

* **No change:** it starts.
* **Verified change** of the scanner or the server IP: it refuses with exit code 10. Run
  `sudo brother-ftp update-ip`, or `sudo brother-ftp start --update-ip` to apply the change and
  start in one step.
* **Scanner not verifiable** (switched off, asleep, unreachable): it refuses.
  `--skip-scanner-check` starts anyway and allows only the **configured** scanner IP.
* **Server IP not found or ambiguous:** it refuses; no option overrides this.

There is no background IP check. If an IP changes while the endpoint runs, vsftpd keeps
allowing only the old scanner IP (it fails closed) until you stop and start it again.

## Command reference

The general form is `brother-ftp COMMAND [options]`. The command (`check`, `start`, `status`,
…) selects the action; options beginning with `--` modify it, and some take a value (for
example `--config FILE`). `brother-ftp COMMAND --help` lists the options of one command, and
`brother-ftp --version` prints the version.

```bash
brother-ftp status --no-detect              # show the state without probing the network
sudo brother-ftp start --update-ip          # apply a verified IP change, then start
sudo brother-ftp install --dry-run          # show what install would change
./brother-ftp check --config my-test.toml   # validate another config file
```

Every command accepts `--config FILE` (`-c`) and `--dry-run` (`-n`). Without `--config`,
`check`, `render` and `install` read `config.toml` next to the program (or, if it does not
exist, `config.example.toml`), and so does `detect`; `status` reads
`/etc/brother-scan-ftp/config.toml` if it exists and the checkout's file otherwise; all other
commands read
`/etc/brother-scan-ftp/config.toml`.

| Command | What it does | Root |
|---|---|---|
| `check` | Validates the config. Unknown keys, wrong types and unsafe values are errors; example values that are still left are reported. | no |
| `render --out DIR` | Writes every generated file, plus `start-plan.sh` with the exact `start` commands, under DIR for review. | no |
| `detect [--no-write]` | Finds the scanner IP (verified by MAC) and this PC's LAN IP and writes them into the config file (and `[delivery] owner` while it is the placeholder); shows the changed lines and keeps a `.bak` copy. It never changes `config.example.toml` or the installed config (use `update-ip` for that). | no |
| `status [--no-detect]` | Shows the version (this copy and the installed one), the state of the transient units, the inbox mount, the listener, the stock vsftpd unit, configured and detected IPs, and the certificate. | no (shows more as root) |
| `update-ip --check` | Reports an IP change without applying it; exit code 10 if something changed. | no |
| `install [--replace-config] [--rotate-password]` | Installs the package, accounts, code and generated files from `./config.toml`. An existing `/etc` config is kept unless `--replace-config` is given, and the existing password is kept unless `--rotate-password` is given. Refuses the example values of `config.example.toml`. Starts nothing and enables nothing. | yes |
| `start [--update-ip] [--skip-scanner-check]` | IP check, re-sync of the generated files, certificate and ufw rule, then mounts the RAM inbox, launches the transient mover and vsftpd and verifies the listener. See [Starting and stopping](#starting-and-stopping). | yes |
| `stop [--no-drain]` | Stops vsftpd, waits up to `quiet_secs` + 30 s for the mover, stops the mover, moves unfinished uploads to `/srv/scanftp/rejected` (through a one-time sandboxed mover run as the owner, `brother-scan-park.service`), unmounts the inbox and deletes `/run/brother-scan-ftp`. | yes |
| `apply [--update-code]` | Re-renders the generated files after you edit `/etc/brother-scan-ftp/config.toml` and restarts the endpoint if it is running. `--update-code` also installs the code of this checkout. | yes |
| `update-ip` | Re-detects the IPs and applies a verified change (restarts the endpoint if it is running). | yes |
| `rotate-password` | Sets and prints a new random FTP password. | yes |
| `rotate-cert [--new-ca]` | Re-issues the server certificate; `--new-ca` also creates a new CA. With `keep_ca_key = false` (the default) no CA key is kept, so this **always** creates a new CA, which must be imported on the Brother again (the command warns). | yes |
| `uninstall [--purge-data] [--purge-package]` | Removes everything brother-ftp created; see [Uninstall](#uninstall). Delivered scans are kept. | yes |

All root commands are idempotent, and with `--dry-run` they print file diffs and commands
instead of running them. They take an exclusive lock (`flock` on `/run/brother-scan-ftp.lock`),
so a second root command started while one is running (for example `stop` during `start`)
refuses at once. When run from a checkout whose code differs from the installed code, `start`,
`apply`, `update-ip` and `rotate-*` refuse, because the units would mix two versions, and
`stop` and `uninstall` print a warning.

## Configuration

All settings are in one TOML file. Every key is described in
[`config.example.toml`](config.example.toml); copy it to `config.toml` and edit the copy.

The system directories are fixed and cannot be changed in the TOML file:
`/etc/brother-scan-ftp` (installed configuration and TLS material),
`/usr/local/lib/brother-scan-ftp` with the link `/usr/local/sbin/brother-ftp`, `/srv/scanftp`
(chroot, RAM inbox mount point and rejected folder), `/run/brother-scan-ftp` with the lock file
`/run/brother-scan-ftp.lock`, and the PAM file `/etc/pam.d/brother-scan-ftp`. The only
configurable directory is the delivery folder, `[delivery] dest`. [PATHS.md](PATHS.md) lists
every path brother-ftp creates.

| Section | Keys |
|---|---|
| `[scanner]` | `mac` (required), `hostname` (mDNS name, optional), `ip` (`"auto"` or the last verified IPv4 address), `probe_ports` (default `[631, 80]`). |
| `[server]` | `interface` (`"auto"` = the interface of the IPv4 default route), `ip`, `cert_names` (extra DNS names in the server certificate). |
| `[delivery]` | `owner` (required), `dest` (default `~/Downloads`), `max_file_mb` (200), `quiet_secs` (15), `max_wait_secs` (900), `reject_max_mb` (512) and `reject_max_files` (1000), the caps of `/srv/scanftp/rejected`, `min_free_mb` (2048, the free space always kept in `dest`), `mover_trigger` (`"path"`: inotify through a transient `.path` unit, the default; `"poll"`: one long-running loop that checks every 5 s). |
| `[ftp]` | `user` (`scanftp`), `port` (21), `pasv_min`/`pasv_max` (50000–50009), `inbox_size` (`"512M"`; plus 64 MiB for vsftpd it must fit in half of the RAM), `inbox_max_files`, `max_clients`, `max_per_ip`, `require_ssl_reuse`, `strict_ssl_read_eof`, `log_ftp_protocol`, `extra_commands`. |
| `[tls]` | `keep_ca_key` (default `false`), `ca_days`, `server_days`, `key_bits` (2048, 3072 or 4096). |
| `[firewall]` | `ufw` (`true`: keep exactly one allow rule while ufw is active; `false`, or ufw inactive: remove any stored rule with the comment `brother-scan-ftp`). |

Rules:

* The `config.toml` in your checkout is used only for the **first** install. From then on,
  **`/etc/brother-scan-ftp/config.toml` is the source of truth**: edit it and run
  `sudo brother-ftp apply`.
* `./brother-ftp detect` writes verified IPs into your `config.toml`. `ip = "auto"` is also
  allowed for the first install; `install` then writes the detected value into the installed copy.
* `update-ip` changes only the two `ip = "…"` lines. Comments are preserved, and the result is
  parsed and validated before it is written.
* Values are validated strictly: private IPv4 addresses only, MAC syntax, safe path
  characters, port ranges and so on. `extra_commands` can never contain verbs that would let a
  client read, list, delete, rename or modify files, or use active mode (RETR, LIST, NLST,
  STAT, DELE, RMD, RNFR, RNTO, SITE, PORT, EPRT, APPE, REST).

## IP changes

### How a new IP is accepted

`detect` and `update-ip` accept a scanner IP only if it

1. is a candidate from the configured IP, an **mDNS** lookup of `[scanner] hostname` (avahi;
   Brother's default name is `BRW<MAC without colons>.local`) or the kernel **neighbour table**
   (`ip neigh`) entry that carries the MAC;
2. lies inside the subnet of the server interface and is not the server's own address;
3. **answers a TCP handshake** on one of `probe_ports` (one connection per candidate, no scanning);
4. and then has **exactly the configured MAC** in the neighbour table.

Exactly one IP must pass; if none or several pass, nothing is changed. A stale ARP entry for
an address that does not answer fails step 3. A device that took over the old IP, or a spoofed
mDNS answer, fails step 4.

The server IP is the primary global IPv4 address on `[server] interface`. If the interface has
several, the configured one is kept, or the tool refuses to choose.

On a verified change, brother-ftp updates `listen_address` in vsftpd.conf, the
`IPAddressAllow=` of the vsftpd unit (always one address), the ufw rule (old rules with the
comment `brother-scan-ftp` are deleted and exactly one new rule is added) and, if its SAN no
longer matches, the server certificate. If the endpoint is running, it is then restarted. The
allow list is never widened: it always holds one IP, verified by MAC.

### TLS certificate and IP changes

The Brother verifies the server certificate against the CA you imported. The certificate's
Subject Alternative Name holds the server IP and `cert_names`, so a change of the **server**
IP requires a new server certificate. A change of the **scanner** IP never affects TLS.

* **`keep_ca_key = true`:** the CA private key is kept, readable by root only
  (`/etc/brother-scan-ftp/tls/ca/ca.key`, mode 0600). A new server certificate is signed by the
  **same CA**, so nothing needs to be imported on the Brother again. The cost: anyone with root
  on this PC can issue certificates that the Brother trusts. Root can read the server key
  anyway, so this adds little. The CA has `pathlen:0` and is trusted only by the Brother.
* **`keep_ca_key = false` (default):** the CA key is deleted right after signing. Every change
  of the server IP then creates a **new CA**, which must be imported on the Brother.
  `apply`, `update-ip` and `start --update-ip` warn when this happens.

Two alternatives were rejected: listing every address of the /24 in the certificate would
create a certificate with about 250 entries that embedded TLS stacks may refuse, and X.509
name constraints are poorly supported by embedded clients.

### The Brother profile's Host Address

After a server IP change, the Brother profile still points to the old address. `update-ip`
prints an "ACTION NEEDED" line with the new address; enter it as the profile's Host Address.

Alternatively, enter a host name from `cert_names` (for example `myhost` or `myhost.local`) as
Host Address. This is safe even if name resolution is spoofed, because a wrong host cannot
present a certificate from your CA, so the Brother does not send the password. It works only if
the Brother can resolve the name: Brother devices use the DNS server they receive by DHCP, and
whether the firmware resolves `.local` (mDNS) names is not documented for the MFC-L3720CDW. Set
the host name in the profile and scan once; if it fails, use the IP address.

## Brother settings

Open `https://<scanner ip>` in a browser. The default administrator password is printed on the
back of the machine ("Pwd"); change it. The menu names below are those of the MFC-L3720CDW;
other models and firmware versions may word them slightly differently.

1. **General > Date & Time:** set the date, time and time zone (enable SNTP under
   **Network > Protocol** to keep the clock correct). A wrong clock can make the certificate
   appear not yet valid.
2. **Network > Security > CA Certificate > Import CA Certificate:**
   * Upload `/etc/brother-scan-ftp/tls/brother-import-ca.crt` (PEM), or `brother-import-ca.der`
     if the PEM file is refused.
   * `/etc/brother-scan-ftp/tls` has mode 0711: you can read these two public files, but you
     cannot list the directory (it also holds the server's private key), so a file manager
     cannot browse it. Copy the file out by its exact path first, for example
     `cp /etc/brother-scan-ftp/tls/brother-import-ca.crt ~/`.
   * Compare the SHA-256 fingerprint with the one printed by `install` (`brother-ftp status`
     shows it too).
3. **Scan > Scan to FTP/SFTP/Network/SharePoint:** set a free profile number to **FTP**, then
   click **Submit**. Until this is done, Scan to FTP on the control panel reports
   "No profile found".
4. **Scan > Scan to FTP/SFTP/Network/SharePoint Profile**, then that profile:

| Field | Value |
|---|---|
| Profile Name | any name, for example `PC-Scans` |
| Host Address | the server IP shown by `install` and `brother-ftp status` (or a `cert_names` host name, see [above](#the-brother-profiles-host-address)) |
| Port Number | `21` |
| Username | `scanftp` |
| Password / Retype Password | the 24-character password printed by `install` (enter it in **both** fields) |
| SSL/TLS | **TLS (Explicit Mode)**. Not "SSL (Implicit Mode)", which expects a server on port 990 and times out here. |
| Verify Server Certificate / CA Certificate | on, with the CA imported in step 2 (not "None") |
| Store Directory | `inbox` |
| File Name | any prefix (avoid `? / \ " : < > \| *`) |
| File Type | PDF (or JPEG, TIFF, XPS) |
| Passive Mode | **On** |

5. With `sudo brother-ftp start` running, click the profile's **Test** button, then scan once
   from the control panel.
6. Optional: disable unused protocols on the Brother and keep its firmware up to date.

## Troubleshooting

```bash
brother-ftp status
journalctl -u brother-scan-ftp -u brother-scan-mover -f
sudo ss -ltnp 'sport = :21'                       # only <server ip>:21, while started
systemd-analyze security brother-scan-ftp.service # while started
systemctl list-unit-files 'brother*'              # empty: nothing is installed or enabled
```

| Symptom on the Brother | Cause and fix |
|---|---|
| Control panel: "No profile found. Set profile from Web Based Management" | No FTP profile exists yet: complete steps 3 and 4 of [Brother settings](#brother-settings). |
| "Server Timeout" or connection timeout | Check that the endpoint is running (`brother-ftp status`) and that SSL/TLS is set to **TLS (Explicit Mode)**. With "SSL (Implicit Mode)" the Brother waits for a TLS handshake that the server never starts. |
| "SSL/TLS Connection Error", even with Verify Server Certificate off | Check the Brother's clock (step 1). If the kernel log (`journalctl -k`) shows `audit: type=1326 … comm="vsftpd"`, vsftpd's own seccomp sandbox stopped the handshake. The shipped template sets `seccomp_sandbox=NO` for this reason, so make sure the installed code is current (`brother-ftp status` shows the installed version; see [Updating](#updating)). |
| "SSL/TLS Connection Error" only with Verify Server Certificate on | The imported CA does not match the server certificate. Import `brother-import-ca.crt` again; with `keep_ca_key = false`, a server IP change creates a new CA. |
| Authentication error | Enter the password again in both fields, or set a new one with `sudo brother-ftp rotate-password`. |
| Scan reported as sent, but nothing in `dest` | Check `/srv/scanftp/rejected` (owned by `owner`, so `ls -l /srv/scanftp/rejected` works without sudo) and `journalctl -u brother-scan-mover`. |

* To see the FTP dialogue, set `[ftp] log_ftp_protocol = true` in
  `/etc/brother-scan-ftp/config.toml`, run `sudo brother-ftp apply` and watch the journal (the
  password is masked). If a verb is answered with `550 Permission denied`, add only that verb
  to `[ftp] extra_commands`.
* **Not recommended:** switching TLS off on the Brother and setting `force_local_logins_ssl=NO`
  in the template. The password then crosses the LAN in cleartext; the damage an attacker can
  do is still limited to uploads into the RAM inbox from the scanner's IP.

### Testing from the workstation

The endpoint accepts only the scanner's IP. To test from the workstation itself, allow its own
IP temporarily (ufw already allows loopback-routed traffic):

```bash
sudo brother-ftp start
S=<server ip>                                    # as shown by brother-ftp status
sudo systemctl set-property --runtime brother-scan-ftp.service IPAddressAllow=$S   # removed by stop
CA=/etc/brother-scan-ftp/tls/brother-import-ca.crt; printf '%%PDF-1.4\n%%%%EOF\n' > /tmp/t.pdf
curl --ssl-reqd --cacert $CA --user scanftp -T /tmp/t.pdf ftp://$S/inbox/   # upload: accepted
curl --ssl-reqd --cacert $CA --user scanftp ftp://$S/inbox/                # LIST: denied
curl --ssl-reqd --cacert $CA --user scanftp ftp://$S/inbox/t.pdf -o -      # RETR: denied
curl --user scanftp -T /tmp/t.pdf ftp://$S/inbox/                           # no TLS: 530
sudo brother-ftp stop        # also removes the temporary allow entry
```

## Updating

To install a newer version, or your own changes, from a checkout:

```bash
cd brother-ftp && git pull                  # or edit the code
VSFTPD_BIN=/usr/sbin/vsftpd python3 -m unittest discover -s tests && sh tests/test_mover.sh
sudo ./brother-ftp apply --update-code      # install the code; restarts the endpoint if running
brother-ftp status                          # the "version" line shows the installed version
```

`apply --update-code` is the one command that should be run from the checkout. It copies the
code to `/usr/local/lib/brother-scan-ftp`, re-renders the generated files with the installed
config and restarts the endpoint if it is running. Your `/etc/brother-scan-ftp/config.toml`,
the FTP password and the certificates are kept.

## Uninstall

```bash
sudo brother-ftp uninstall                                   # keeps /srv/scanftp and the masked vsftpd package
sudo brother-ftp uninstall --purge-data --purge-package      # removes those as well
```

`uninstall` first stops anything that is running. It then removes exactly what is listed in
[PATHS.md](PATHS.md): the transient units and the inbox mount, `/run/brother-scan-ftp`, the ufw
rule, the PAM file, the sshd snippet, the `/usr/local/sbin/brother-ftp` symlink, the accounts
and groups, `/etc/brother-scan-ftp` (config and TLS keys) and `/usr/local/lib/brother-scan-ftp`;
with `--purge-data` also `/srv/scanftp`, and with `--purge-package` the vsftpd package and its
mask. Delivered scans are never touched. Afterwards, delete the profile and the imported CA on
the Brother. PATHS.md also lists the equivalent manual commands.

## Security

### Threat model

**Assets:** the workstation (in particular your home directory and root), the scans and the
FTP password.

**Adversaries considered:**

1. Any other device on the LAN, including IoT devices, guests and containers on the Docker
   bridge. It may connect, guess passwords or try to exploit the daemon.
2. A LAN sniffer, or an ARP, IP or mDNS spoofer.
3. Someone who has learned the FTP password, for example from the Brother's configuration.
4. Malicious uploads: unusual names, symbolic links, very large files or content that is not a scan.

**Out of scope:** a fully compromised Brother firmware (treat scans like downloads from the
internet) and an attacker who already has root on the workstation.

### Server choice: vsftpd from Ubuntu main

vsftpd is a small C daemon with privilege separation by design, a good security record and
security support in Ubuntu **main**. It offers explicit FTPS, a post-login command allow list
(`cmds_allowed`), write-only operation (`download_enable=NO`, `dirlist_enable=NO`), chroot and
a dedicated unprivileged helper user.

| Alternative | Reason it was not chosen |
|---|---|
| pure-ftpd | No equivalent of `cmds_allowed`, more features than needed, and in universe rather than main. |
| proftpd | Large and modular (`mod_copy` had the pre-authentication vulnerability CVE-2015-3306); its Apache-style configuration is easy to get subtly wrong. |
| pyftpdlib | Needs pip or universe packages plus pyOpenSSL; a single process without privilege separation. |
| socket activation | Loses vsftpd's standalone limits; the per-connection root process stays the same. |
| SMB "Scan to Network" | Samba is a much larger attack surface. |
| pull scanning (eSCL, `sane-airscan`) | Needs no server and is therefore the most secure option, but it does not allow starting a scan from the control panel. |

### Hardening layers (outermost first)

1. **Firewall (ufw):** the inbound default is `DROP`. One rule allows only
   `<scanner> → <server>` on tcp/21 and tcp/50000-50009.
2. **systemd `IPAddressDeny=any` and `IPAddressAllow=<scanner>`:** a kernel cgroup eBPF filter
   on every packet of the service. It applies even if ufw is disabled or Docker rewrites iptables.
3. **`listen_address=<LAN IP>`, IPv4 only:** nothing listens on Wi-Fi, `docker0` or IPv6.
4. **TLS required for login and data:** TLS 1.2 and 1.3 with AEAD ciphers and forward secrecy
   only. A private CA signs the server certificate and the Brother verifies it, so a spoofed
   server cannot obtain the password.
5. **One account, allow-listed twice:** vsftpd `userlist` and a dedicated PAM stack
   (`pam_listfile` allow list and `pam_unix`).
   * `scanftp` has the shell `/usr/sbin/nologin`, no supplementary groups and a random
     24-character password that is used nowhere else.
   * An `sshd` `DenyUsers` drop-in is written in advance, in case an SSH server is installed later.
6. **Write-only, minimal verbs:**
   * no RETR and no LIST;
   * `cmds_allowed` = `ABOR,AUTH,CWD,EPSV,FEAT,MODE,NOOP,OPTS,PASS,PASV,PBSZ,PROT,PWD,QUIT,STOR,STRU,SYST,TYPE,USER`, plus vetted `extra_commands`;
   * no active mode, so the server never opens outgoing connections;
   * `pasv_promiscuous=NO` and a fixed passive port range.
7. **Chroot and privilege separation:**
   * each session runs as `scanftp`, chrooted into a root-owned, read-only directory in which
     only `inbox/` is writable;
   * a dedicated `scanftp-nopriv` helper user and `session_support=NO`;
   * vsftpd's own `seccomp_sandbox` is **off**: with the OpenSSL 3 of Ubuntu 24.04 it kills the
     pre-login process on `setsockopt()` during the TLS handshake. The systemd
     `SystemCallFilter` (layer 8) still applies to the whole service.
8. **systemd sandbox for vsftpd:** `systemd-analyze security` rates the unit **2.3 "OK"**,
   compared with **9.4 "UNSAFE"** for the stock `vsftpd.service`.
   * `ProtectSystem=strict` and `ProtectHome=yes`;
   * only `CAP_NET_BIND_SERVICE CAP_SETUID CAP_SETGID CAP_SYS_CHROOT`; without `CAP_SYS_ADMIN`,
     vsftpd's `isolate` features are switched off;
   * `NoNewPrivileges`, `SystemCallFilter=@system-service chroot` with `SystemCallErrorNumber=EPERM`,
     `MemoryDenyWriteExecute`, `RestrictNamespaces`, `PrivateDevices`;
   * `TasksMax` and `MemoryMax` limits. `MemoryMax` is `inbox_size` + 64 MiB, because tmpfs
     pages are charged to the unit that writes them.
9. **RAM inbox (tmpfs):** 512 MiB (`inbox_size`, at least `max_file_mb`, so two scans of the
   maximum size fit with the defaults), `nr_inodes=1024`, `noexec,nosuid,nodev`.
   * Disk use is bounded. Only delivered scans and rejects reach the disk. Delivered scans are
     not limited in number (each is a checked scan of at most `max_file_mb`), but the mover
     never lets `dest` drop below `min_free_mb` of free space (or 10000 free inodes). Below
     that, scans wait in the RAM inbox, and once it is full, further uploads fail on the
     Brother. A client that knows the password can therefore fill `dest` down to that reserve,
     but not the whole disk.
   * `/srv/scanftp/rejected` is limited to `reject_max_mb` and `reject_max_files`. The oldest
     rejects (hidden entries included) are removed first; a reject that does not fit is deleted
     and only logged. The same applies to uploads parked by `stop`.
   * Accepted trade-off: a scan that has not been moved yet (about 15 s) is lost on a power failure.
10. **Mover:** started by a transient `.path` unit (inotify), or, with `mover_trigger = "poll"`,
    run as one long-running loop that checks the inbox every 5 s. It runs as **you**, without
    network access and without capabilities; `systemd-analyze security` rates it 0.7 "SAFE".
    * It receives access to the inbox group only inside its unit (`SupplementaryGroups=`), and
      it sees only the inbox, the rejected folder and the destination.
    * It accepts only regular, non-hidden files with a name of at most 100 bytes, the extension
      pdf, jpg, jpeg, tif, tiff, xps or oxps, a size of at most `max_file_mb`, matching magic
      bytes, no change for `quiet_secs`, and a complete end marker (PDF `%%EOF`, JPEG `FFD9`,
      XPS ZIP end record). TIFF has no end marker, so for a TIFF every page directory (IFD) in
      its chain, every tag value and every strip or tile it references must lie inside the file.
    * In the delivered name, every byte other than `A-Za-z0-9._-` is replaced by `_`
      (`Scän 01.pdf` becomes `Sc__n_01.pdf`).
    * The content checks run on the mover's private copy in `dest`, not on the inbox file, so
      the FTP client cannot swap the content after the check. A file that is still incomplete
      after `max_wait_secs` is rejected; an empty file is rejected once it has not changed for
      `quiet_secs`.
    * Delivery copies the file, compares the copy with the original, flushes it to disk,
      publishes it under a free name without overwriting anything and flushes the directory.
      Only then is the inbox file deleted. If any step fails (for example because the
      destination is full), the scan stays in the inbox and is retried. The private copy is a
      hidden `.incoming.XXXXXXXX` file in `dest`; it is removed on every failure, when the mover
      is stopped, and, after a hard kill, at the mover's next start.
    * Each accepted scan becomes a **new file owned by you, mode 0600**. Everything else goes to
      `/srv/scanftp/rejected`.
11. **Logging** goes to the journal: `journalctl -u brother-scan-ftp -u brother-scan-mover`.
12. **Not running by default:** no unit file, no start at boot, no timer. The attack surface
    exists only between `start` and `stop`.

### Transient units instead of installed unit files

Nothing is installed into `/etc/systemd/system`.
[`templates/brother-scan-ftp.props.in`](templates/brother-scan-ftp.props.in) and
[`templates/brother-scan-mover.props.in`](templates/brother-scan-mover.props.in) hold the unit
properties, which are passed as `systemd-run --property=…`; `stop` runs the mover sandbox once
more as `brother-scan-park.service` (`PARK=1`). Every property name was checked against the
transient-property parser of systemd 255 (`src/shared/bus-unit-util.c`).
`brother-ftp render` writes `start-plan.sh` with the exact commands.

| Part | Implementation | Trade-off |
|---|---|---|
| vsftpd service | transient `brother-scan-ftp.service` via `systemd-run --collect` | `start` creates `/run/brother-scan-ftp/empty` (root, 0555) and `stop` deletes it (no `RuntimeDirectory=`). |
| RAM inbox | `mount -t tmpfs` by `start`, `umount` by `stop`; both units have `RequiresMountsFor=` | The mount point on disk is **root:root 0555**, so if the tmpfs is not mounted, uploads fail instead of landing on the disk. |
| mover | transient `.path` and `.service` pair via `systemd-run --path-property=DirectoryNotEmpty=…` (or `mover_trigger = "poll"`) | none |
| IP check | runs at every `start`, no timer | IP changes are not detected while running; the endpoint fails closed instead. |
| boot | nothing starts at boot | `sudo brother-ftp start` is needed after every reboot; scans sent while it is stopped fail on the Brother, and nothing is stored on the PC. |
| `systemd-analyze security` | works only while the units run | review offline with `render` and the props files. |

### Residual risks

* **IP and MAC addresses can be spoofed on a LAN.** The password, TLS and server certificate
  verification are what stop a spoofer. With `start --update-ip`, a device that spoofs the MAC
  and also answers on port 631 or 80 could move the one-address allow list to itself. It would
  still need the password, and it still could not read anything. Plain `start`, which only
  refuses, keeps a person in the loop.
* **The ufw rule is persistent** (it is created by `install`). While the endpoint is stopped,
  nothing listens on those ports, so the rule opens nothing. `uninstall` removes it, also when
  ufw is inactive.
* **Anyone with access to the Brother's administrator interface can read the FTP password.**
  They can then upload files into the bounded RAM inbox, and the mover rejects anything that is
  not a valid scan.
* **`require_ssl_reuse` and `strict_ssl_read_eof` default to `false`** for compatibility with
  embedded clients. Try `true` once scanning works.
* **The content of PDF files is not sanitised.**

## Scanner capabilities (MFC-L3720CDW)

According to the Brother Online User's Guide for HL-L3300CDW / DCP-L3560CDW / **MFC-L3720CDW** /
MFC-L3760CDW / MFC-L3765CDW / MFC-L3780CDW:

| Feature | MFC-L3720CDW | Source |
|---|---|---|
| Scan to FTP:<br>• host name or IP (≤ 64 characters)<br>• **port** (default 21)<br>• user name and password (≤ 32)<br>• Store Directory (≤ 60, no leading `/`)<br>• file name prefix and 6-digit counter | yes | [Set up a Scan to FTP Profile][bfpt] |
| **SSL/TLS** on the FTP profile, with a selectable **CA Certificate** | yes | [bfpt] |
| **Passive Mode** on/off (default on) | yes | [bfpt] |
| Import your own CA certificate (Network > Security > CA Certificate) | yes | [Import a CA Certificate][bca] |
| Scan to **SFTP** | **no**, MFC-L3780CDW only | [Scan to SSH Server (SFTP)][bsftp] |

[bfpt]: https://support.brother.com/g/s/id/htmldoc/mfc/cv_dcpl3520cdw/use/html/GUID-7EA67390-7BD6-4943-AF55-5E9E5343353B_1.html
[bsftp]: https://support.brother.com/g/s/id/htmldoc/mfc/cv_dcpl3520cdw/use/html/GUID-6E10D885-63ED-4C66-A39E-531EF7170C1A_1.html
[bca]: https://support.brother.com/g/s/id/htmldoc/mfc/cv_dcpl3520cdw/use/html/GUID-FBAC6FC1-A9DE-4B9E-ABAB-0374F94AFDB8_1.html

## Repository layout

```
brother-ftp                            the tool (Python 3 standard library)
libexec/mover                          the mover (POSIX sh and coreutils)
config.example.toml                    commented example configuration; copy it to config.toml
templates/vsftpd.conf.in               vsftpd configuration, @PLACEHOLDERS@ filled from the config
templates/pam.brother-scan-ftp.in      PAM stack of the FTP account
templates/brother-scan-ftp.props.in    sandbox properties of the transient vsftpd unit
templates/brother-scan-mover.props.in  sandbox properties of the transient mover unit
tests/test_brother_ftp.py              unit tests of the tool (unittest)
tests/test_mover.sh                    tests of the mover with sample files
PATHS.md                               every system change, with manual removal commands
LICENSE                                MIT License
.gitignorekeeps local configuration, secrets and render output out of git
```

## Testing

The tests run without root and change nothing on the system:

```bash
VSFTPD_BIN=/usr/sbin/vsftpd python3 -m unittest discover -s tests   # tool
sh tests/test_mover.sh                                              # mover
```

* **Unit tests (69; 1 is skipped unless `VSFTPD_BIN` points to a vsftpd binary).** They pass on
  Ubuntu 24.04 (Python 3.12) and cover:
  * config validation (unsafe values and unknown sections or keys are rejected), the shipped
    `config.example.toml` (generic, refused by `install` until edited) and comment-preserving TOML edits;
  * rendering without leftover placeholders, the vsftpd syntax, the `render` command, and no
    systemd unit file among the generated files;
  * the start plan: tmpfs options, the transient vsftpd unit with exactly one `IPAddressAllow=`
    and the full sandbox, the mover in `path` and `poll` mode;
  * the start IP check: no change, change (refused with exit code 10), `--update-ip`, unverified
    scanner, and `--skip-scanner-check`, which never excuses a server change;
  * `detect` writing the config: verified IPs and the owner placeholder are written with a
    diff, a `.bak` copy and mode 0600, comments are kept, nothing is written with
    `--no-write` or `--dry-run`, unverified values are not written, and the example, the
    installed config, symbolic links and invalid values are refused;
  * detection: scanner moved, old IP taken over by another MAC, spoofed mDNS, stale ARP entry
    without an answer, ambiguous MAC, address outside the subnet or of the PC itself, server
    moved, `interface = "auto"`;
  * certificate issuing with the real `openssl`: an IP change re-issues under the same CA,
    `keep_ca_key = false` forces a new CA, `openssl verify -verify_ip` passes, and the
    `rotate-cert` warning names the actual cause;
  * every rendered vsftpd option is in the option list of Ubuntu's vsftpd 3.0.5 (an unknown
    option makes vsftpd refuse to start);
  * `stop`'s park run, `reject_max_files`, `min_free_mb` and the inbox size check against the RAM;
  * the exclusive lock of root commands and the refusal to run from a checkout that differs
    from the installed code;
  * ufw against a fake `ufw`: replace on change, removal with `ufw = false` or ufw inactive,
    uninstall, the `--dry-run` rule;
  * clear errors for a destination that the owner cannot create or write; `usermod` only when
    something differs;
  * the version: one number for the tool, the mover and the rendered vsftpd.conf, the
    installed version shown by `status`, and the version stated in this README;
  * the MIT/SPDX header in every source, script, template and configuration file, `--version`,
    and the test count stated in this README.
* **Mover tests** (real files in temporary directories): good and bad samples and poll mode;
  content swapped between check and copy; an inbox file that cannot be deleted (no duplicate
  delivery); XPS end record exactly at the end; TIFF structure (truncated strip, missing IFD,
  both byte orders); hidden entries and the entry cap of the rejected folder; `PARK=1`; the
  free-space reserve; stale and interrupted `.incoming` files; empty files; non-ASCII names;
  directory flush before the inbox file is deleted.

Verified on the reference system (Ubuntu 24.04, MFC-L3720CDW):

* **vsftpd parses the configuration.** The rendered `vsftpd.conf` is accepted by Ubuntu's
  `vsftpd 3.0.5-0ubuntu3.1` binary. The man page names `ssl_tlsv1_1`/`_2`/`_3`, but the binary
  only accepts `ssl_tlsv11`/`12`/`13`; `userlist_log` and `reverse_lookup_enable` do not exist
  in this build and are not used.
* **TLS behaviour.** A test instance with this configuration accepted TLS 1.2
  ECDHE-RSA-AES256-GCM and TLS 1.3 with the generated certificate verified against the CA,
  refused CBC cipher suites, and answered a cleartext `USER` with
  `530 Non-anonymous sessions must use encryption.`
* **Detection.** `detect` and `update-ip --check` found the scanner by mDNS and by MAC; a
  deliberately wrong configured IP was reported as a change with exit code 10.
* **Package auto-start.** Ubuntu's vsftpd postinst runs `invoke-rc.d vsftpd start`, so
  `install` suppresses it with a temporary `policy-rc.d` and then masks the stock unit.
* **systemd exposure** (`systemd-analyze security --offline`): vsftpd unit 2.3, mover unit 0.7,
  stock `vsftpd.service` 9.4 for comparison.
* **End to end.** `install`, `start`, the profile's **Test** button and real scans from the
  control panel worked; the scans arrived in `~/Downloads` through the transient `.path`
  trigger. This test led to two settings that are now built in: vsftpd's `seccomp_sandbox` is
  off, and the Brother profile must use **TLS (Explicit Mode)**.

## Version

This is brother-ftp 1.0.0, the first public release. Version numbers follow
[Semantic Versioning](https://semver.org/): the command line, the configuration keys and the
installed paths are the public interface. `brother-ftp --version` prints the version, and
`brother-ftp status` also shows the version of the installed copy.

## Author

Spare Cycles Lab ([sparecycleslab@gmail.com](mailto:sparecycleslab@gmail.com))

[https://x.com/sparecycleslab](https://x.com/sparecycleslab)

## License

This software is licensed under the MIT License. Copyright (c) 2026 Spare Cycles Lab. The full
license text is in [LICENSE](LICENSE).

## Disclaimer

This project is not affiliated with, endorsed by, or sponsored by Brother Industries, Ltd.
Brother and the product names mentioned are trademarks of their respective owners. The
software is provided "as is", without warranty of any kind (see [LICENSE](LICENSE)). You are
responsible for the security of the systems on which you install it.
