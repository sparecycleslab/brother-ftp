# PATHS.md: every system change brother-ftp makes, and how to undo it by hand

This is the complete list of what `sudo brother-ftp install` (and later `apply`,
`update-ip`, `rotate-*`) creates or modifies, plus what `sudo brother-ftp start`
creates **transiently**. `sudo brother-ftp uninstall` removes the same list (see
[the last section](#4-what-uninstall-does)). Values shown are for the defaults of
`config.example.toml` (FTP user `scanftp`, destination `~/Downloads`). `<owner>` is
your `[delivery] owner`, `<scanner ip>` / `<server ip>` are the two `ip` values.

Nothing here is a systemd unit file, and nothing is enabled at boot.

## 0. In your checkout (not a system change)

| Path | Owner / mode | Purpose |
|---|---|---|
| `config.toml` | you, 0600 once `detect` has written it | Your configuration with personal data (MAC, IPs, login name). Git-ignored. `detect` updates it. |
| `config.toml.bak` | you, 0600 | The previous content, kept by `detect` each time it changes `config.toml`. Git-ignored; delete it when no longer needed. |
| `DIR/start-plan.sh`, `DIR/etc/…` | you, 0644 | Output of `./brother-ftp render --out DIR` for review; it contains the IPs, the login name and the destination path. Git-ignored when DIR lies inside the checkout; delete it when no longer needed. |

## 1. Persistent: created by `install`

### Package

| Item | Details | Purpose |
|---|---|---|
| `vsftpd` 3.0.5 (Ubuntu main) | `apt-get install --no-install-recommends vsftpd`. All its dependencies are already on a standard 24.04 desktop, so it is the only new package. | The FTPS daemon. |
| `/usr/sbin/policy-rc.d` | **Temporary**, 0755 root, `exit 101`. Exists only while apt runs and is deleted afterwards (also on failure). `install` refuses if the file already exists. | Stops the package's postinst from starting the stock daemon. |

Files the **package** itself installs (owned by dpkg, removed by `apt purge`):
`/usr/sbin/vsftpd`, `/usr/bin/vsftpdwho`, `/etc/vsftpd.conf`, `/etc/ftpusers`,
`/etc/pam.d/vsftpd`, `/etc/init.d/vsftpd`, `/etc/logrotate.d/vsftpd`,
`/usr/lib/systemd/system/vsftpd.service`, `/usr/lib/tmpfiles.d/vsftpd.conf`,
`/usr/share/doc/vsftpd/*`, `/usr/share/man/man5/vsftpd.conf.5.gz`,
`/usr/share/man/man8/vsftpd.8.gz`, `/usr/share/apport/package-hooks/vsftpd.py`,
`/usr/share/bug/vsftpd`, `/usr/share/lintian/overrides/vsftpd`.
None of them is used by brother-ftp except `/usr/sbin/vsftpd`.

What the package's **maintainer scripts** do (not brother-ftp's doing, but part of installing it):

| Change | Removed by |
|---|---|
| System user + group **`ftp`** (home `/srv/ftp`, nologin) | `apt purge vsftpd` (postrm) |
| Directory **`/srv/ftp`** (root:ftp 0755) | `apt purge vsftpd` (postrm, if empty) |
| debconf answers `vsftpd/username`, `vsftpd/directory` | `apt purge vsftpd` |
| `deb-systemd-helper enable`: `/etc/systemd/system/multi-user.target.wants/vsftpd.service` + `/var/lib/systemd/deb-systemd-helper-enabled/…` | the link is removed again by brother-ftp's `systemctl disable` (below); the state files by `apt purge` |
| `update-rc.d vsftpd defaults`: `/etc/rc[2-5].d/S01vsftpd`, `/etc/rc[016].d/K01vsftpd` | `apt purge vsftpd` |
| `systemd-tmpfiles --create`: `/run/vsftpd/empty` | tmpfs; gone at reboot |
| dpkg/apt bookkeeping: `/var/lib/dpkg/info/vsftpd.*`, `/var/log/apt/*`, `/var/log/dpkg.log` | dpkg (log lines stay) |

### Stock service mask

| Path | Owner / mode | Purpose |
|---|---|---|
| `/etc/systemd/system/vsftpd.service` → `/dev/null` | root, symlink | `systemctl disable --now` + `systemctl mask vsftpd.service`: the stock (unsandboxed, all-interfaces) vsftpd can never start. Re-checked at every `start`/`apply`. |

### Accounts (`/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/gshadow`)

| Account | Details | Purpose |
|---|---|---|
| user **`scanftp`** | system user, primary group `scanftp`, no supplementary groups, home `/srv/scanftp/root` (not created by useradd), shell `/usr/sbin/nologin`, random 24-char password hash in `/etc/shadow` | The only FTP login (used by the Brother). |
| group **`scanftp`** | system group | Owns the RAM inbox; the mover gets it via `SupplementaryGroups=` only inside its unit. |
| user **`scanftp-nopriv`** + group **`scanftp-nopriv`** | system, home `/nonexistent`, nologin, no password | vsftpd's unprivileged helper (`nopriv_user`). |

Shadow-utils side effect: `groupadd`/`useradd`/`chpasswd`/`userdel`/`groupdel` (and `usermod`, which `install`/`apply` run only if the shell or supplementary groups of `scanftp` differ) also rewrite the backup copies `/etc/passwd-`, `/etc/shadow-`, `/etc/group-` and `/etc/gshadow-`. They are not removed by `uninstall` (they are the system's own backups and are rewritten on the next account change).

### Files and directories

| Path | Owner / mode | Purpose |
|---|---|---|
| `/etc/brother-scan-ftp/` | root:root 0755 | Config dir. |
| `/etc/brother-scan-ftp/config.toml` | root:root 0644 | The single source of truth (copy of your checkout's `config.toml`, with `"auto"` IPs resolved; `update-ip` edits the two `ip` lines). |
| `/etc/brother-scan-ftp/vsftpd.conf` | root:root 0644 | Rendered vsftpd config (listen address, TLS, verb allow-list, chroot…). |
| `/etc/brother-scan-ftp/user_list` | root:root 0644 | vsftpd `userlist_file` and PAM `pam_listfile` allow-list: `scanftp`. |
| `/etc/brother-scan-ftp/tls/` | root:root 0711 | TLS material. |
| `/etc/brother-scan-ftp/tls/server.key` | root:root 0600 | Server private key. |
| `/etc/brother-scan-ftp/tls/server.crt` | root:root 0644 | Server certificate (SAN = server IP + `cert_names`). |
| `/etc/brother-scan-ftp/tls/brother-import-ca.crt` / `.der` | root:root 0644 | The private CA certificate to import on the Brother (PEM / DER). |
| `/etc/brother-scan-ftp/tls/ca/` | root:root 0700 | Signing work dir (temporary `.work.*` subdirs are deleted after use). |
| `/etc/brother-scan-ftp/tls/ca/ca.key` | root:root 0600 | **Only if `keep_ca_key = true`** (default `false`: deleted right after signing). |
| `/etc/pam.d/brother-scan-ftp` | root:root 0644 | Dedicated PAM stack: `pam_listfile` allow + `pam_unix`; session/password `pam_deny`. |
| `/etc/ssh/sshd_config.d/90-brother-scan-ftp.conf` | root:root 0644 | `DenyUsers scanftp scanftp-nopriv`. **Only written if `/etc/ssh/sshd_config.d` exists** (normally only when `openssh-server` is installed). |
| `/usr/local/lib/brother-scan-ftp/` | root:root 0755 | Root-owned copy of the tool, so root never runs code from `$HOME`. |
| `/usr/local/lib/brother-scan-ftp/brother-ftp` | root:root 0755 | The tool. |
| `/usr/local/lib/brother-scan-ftp/libexec/mover` | root:root 0755 | The mover (POSIX sh). |
| `/usr/local/lib/brother-scan-ftp/templates/*.in` | root:root 0644 | vsftpd.conf, PAM and transient-unit property templates. |
| `/usr/local/sbin/brother-ftp` | root, symlink → `/usr/local/lib/brother-scan-ftp/brother-ftp` | So `sudo brother-ftp …` works. |
| `/srv/scanftp/` | root:root 0755 | Base dir. |
| `/srv/scanftp/root/` | root:root 0555 | FTP chroot (root-owned, read-only). |
| `/srv/scanftp/root/inbox/` | root:root 0555 | **Mount point only.** Unwritable on disk; `start` mounts the tmpfs here. |
| `/srv/scanftp/rejected/` | `<owner>`:`<owner>` 0700 | Rejected uploads and unfinished uploads parked by `stop`. Capped by the mover at `[delivery] reject_max_mb` and `reject_max_files` (oldest first, hidden entries included); `stop` parks leftovers through the mover too (`brother-scan-park.service`), so root never writes here. |
| `~<owner>/Downloads` (the `dest`) | `<owner>`:`<owner>` 0700 | **Only created if missing**, as `<owner>` (an existing directory is left untouched); `install`/`apply`/`start` stop with a clear error if `<owner>` cannot create or write it. Delivered scans are 0600 files owned by `<owner>`. While a scan is being taken, the mover keeps it in a hidden temp file `.incoming.XXXXXXXX` here; it is removed on success, on any error, when the mover is stopped, and (after a hard kill) at the mover's next start. |

### Firewall

| Item | Details | Purpose |
|---|---|---|
| one **ufw** rule, comment `brother-scan-ftp` | `ufw allow proto tcp from <scanner ip> to <server ip> port 21,50000:50009 comment brother-scan-ftp`, stored in `/etc/ufw/user.rules` (ufw also rewrites that file's timestamps). Only if `[firewall] ufw = true` and ufw is active. Replaced (never duplicated) on an IP change. With `ufw = false` or ufw inactive, `install`/`start`/`apply` remove any stored rule with this comment (ufw keeps rules while inactive, and they would become live when ufw is enabled). | Lets only the scanner reach the FTP ports. Persistent, but nothing listens while stopped. |

### Logs

vsftpd and the mover log to the systemd journal (`journalctl -u brother-scan-ftp -u brother-scan-mover`), rotated by journald. brother-ftp writes no log files of its own.

## 2. Transient: created by `start`, removed by `stop` (and by any reboot)

| Item | Details | Purpose |
|---|---|---|
| `/run/brother-scan-ftp/` | root:root 0755 (tmpfs `/run`) | Runtime dir. |
| `/run/brother-scan-ftp/empty/` | root:root 0555 | vsftpd `secure_chroot_dir` (empty jail for its helpers). |
| tmpfs on `/srv/scanftp/root/inbox` | source name `brother-scan-inbox`; `size=512M,nr_inodes=1024,mode=2770,uid=scanftp,gid=scanftp,nosuid,nodev,noexec,noatime` | The only place the FTP user can write. RAM only. |
| transient unit **`brother-scan-ftp.service`** | `systemd-run --collect`; definition in `/run/systemd/transient/brother-scan-ftp.service` | vsftpd with the full sandbox (`templates/brother-scan-ftp.props.in`). |
| transient units **`brother-scan-mover.path`** + **`brother-scan-mover.service`** | `/run/systemd/transient/brother-scan-mover.{path,service}` (with `mover_trigger = "poll"` only the `.service`) | Sandboxed mover (`templates/brother-scan-mover.props.in`). |
| transient unit **`brother-scan-park.service`** | `systemd-run --wait --collect`, exists only for seconds during `stop` | The same sandboxed mover with `PARK=1`: moves unfinished uploads from the inbox into `/srv/scanftp/rejected`, within the caps. |
| systemd drop-ins for those units | `/run/systemd/transient/*.d/` only if you use `systemctl set-property --runtime` | — |
| (re-sync) | `start` also re-renders the persistent files, certificate and ufw rule above if they differ from `config.toml`; with `--update-ip` it rewrites the two `ip` lines in `config.toml` | Keeps the install consistent. |

Not removed by `stop`: the lock file `/run/brother-scan-ftp.lock` (root:root 0600, tmpfs `/run`).
It keeps two root `brother-ftp` commands from running at the same time, is created by the first
root command (not only `start`), and is removed by `uninstall` or at reboot.

## 3. Removing everything by hand

Run in this order (each command is safe to run if the item is already gone).
Prefer `sudo brother-ftp uninstall [--purge-data] [--purge-package]`, which does the same.

```bash
# --- transient state (what `start` created) -- same as `sudo brother-ftp stop`
sudo systemctl stop brother-scan-ftp.service brother-scan-mover.path brother-scan-mover.service brother-scan-park.service
sudo systemctl reset-failed brother-scan-ftp.service brother-scan-mover.path brother-scan-mover.service brother-scan-park.service 2>/dev/null
mountpoint -q /srv/scanftp/root/inbox && sudo umount /srv/scanftp/root/inbox
sudo rm -rf /run/brother-scan-ftp /run/brother-scan-ftp.lock

# --- firewall rule(s) with comment brother-scan-ftp (works with ufw active or inactive)
sudo ufw show added | grep "comment 'brother-scan-ftp'"
sudo ufw delete allow from <scanner ip> to <server ip> port 21,50000:50009 proto tcp comment 'brother-scan-ftp'
#   ^ one `sudo ufw delete ...` per listed line: the line without its leading "ufw"

# --- single files
sudo rm -f /etc/pam.d/brother-scan-ftp
sudo rm -f /etc/ssh/sshd_config.d/90-brother-scan-ftp.conf
sudo rm -f /usr/local/sbin/brother-ftp

# --- accounts (removes their /etc/passwd, /etc/shadow, /etc/group, /etc/gshadow entries)
sudo userdel scanftp
sudo userdel scanftp-nopriv
sudo groupdel scanftp-nopriv 2>/dev/null   # normally already removed by userdel
sudo groupdel scanftp 2>/dev/null        # userdel may already have removed it

# --- config, TLS keys, code
sudo rm -rf /etc/brother-scan-ftp
sudo rm -rf /usr/local/lib/brother-scan-ftp

# --- data dirs (rejected uploads!) -- `uninstall --purge-data`
sudo rm -rf --one-file-system /srv/scanftp

# --- package + mask -- `uninstall --purge-package`
sudo systemctl unmask vsftpd.service                       # removes /etc/systemd/system/vsftpd.service -> /dev/null
printf '#!/bin/sh\nexit 101\n' | sudo tee /usr/sbin/policy-rc.d >/dev/null && sudo chmod 755 /usr/sbin/policy-rc.d
sudo apt-get purge -y vsftpd                               # also removes user/group ftp, /srv/ftp, rc?.d links, debconf answers
sudo rm -f /usr/sbin/policy-rc.d
```

Not removed by either way: delivered scans in `~/Downloads`, journal entries, apt/dpkg log lines.
On the Brother: delete the FTP profile and the imported CA (Network > Security > CA Certificate).

Check that nothing is left:

```bash
systemctl list-units --all 'brother-scan*'; systemctl list-unit-files 'brother*' 'vsftpd*'
getent passwd scanftp scanftp-nopriv ftp; getent group scanftp scanftp-nopriv ftp
ls -d /etc/brother-scan-ftp /usr/local/lib/brother-scan-ftp /usr/local/sbin/brother-ftp \
      /etc/pam.d/brother-scan-ftp /etc/ssh/sshd_config.d/90-brother-scan-ftp.conf /srv/scanftp /run/brother-scan-ftp 2>&1
sudo ufw show added | grep brother-scan-ftp; dpkg -l vsftpd
```

## 4. What `uninstall` does

`sudo brother-ftp uninstall` runs, in order: `stop` (transient units, inbox
unmount with unfinished uploads parked in `/srv/scanftp/rejected`, `/run/brother-scan-ftp`)
→ deletes every ufw rule commented `brother-scan-ftp` (from `ufw show added`, so also while ufw is inactive)
→ removes `/etc/pam.d/brother-scan-ftp`, the sshd snippet, `/usr/local/sbin/brother-ftp`
→ `userdel scanftp scanftp-nopriv`, `groupdel scanftp-nopriv scanftp`
→ removes `/etc/brother-scan-ftp` and `/usr/local/lib/brother-scan-ftp`.
`--purge-data` also removes `/srv/scanftp`; `--purge-package` unmasks and purges vsftpd
(with the same temporary `policy-rc.d`). Without `--purge-package` the package stays
installed with the stock service masked. The last step deletes the lock file
`/run/brother-scan-ftp.lock`.
