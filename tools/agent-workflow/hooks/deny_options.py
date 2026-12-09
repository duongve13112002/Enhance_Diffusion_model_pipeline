"""Option grammars the deny guard reads to find base changes, path joins and recursive mutations (fix rounds 6-7).

Every table is protocol-bound: it restates a program's documented options (GNU/BSD man pages, curl/wget/rsync manuals,
PowerShell cmdlet help) or the shell/.NET surface. The guard uses them as ALLOWLISTS: an option of a listed program that
is not in its table is refused (fail closed), so a missing entry can only cause a false deny, never a bypass. Each
program resolves abbreviations against its own table only (no shared table). Standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass

ANY = "*"  # every short option letter is known (the program's letters cannot change a base)


@dataclass(frozen=True)
class DirSpec:
    """One program's option grammar, as far as the deny guard needs it."""

    known_short: str = ""  # every accepted short letter, or ANY
    known_long: frozenset[str] = frozenset()  # every accepted long option (no dashes)
    # short letters that take a value (the rest of the cluster or the next word)
    value_short: str = ""
    # long options whose value may be the next word (stop_at_operand only)
    value_long: frozenset[str] = frozenset()
    # writes names read from its input (archive members, patch headers) below its base
    names_from_input: bool = False
    # git `-c key=value`: a work-tree key is a base change, an include is refused
    config_short: str = ""
    # names_from_input applies only in extract mode when any of these is set (tar x, cpio -i/-p, 7z x/e).
    extract_short: str = ""
    extract_long: frozenset[str] = frozenset()
    extract_operands: frozenset[str] = frozenset()  # first operand naming the extract command (7z)
    # no allowlist (option set unbounded; only the listed dir options are read)
    open_options: bool = False
    dir_short: str = ""  # short letters whose value is a base directory for the other operands
    dir_long: frozenset[str] = frozenset()
    refuse_short: str = ""  # value is a command, an option string or rewrites member names
    refuse_long: frozenset[str] = frozenset()
    abbrev: bool = True  # getopt_long resolves unambiguous prefixes of long options
    stop_at_operand: bool = False  # options end at the first operand (env, git global options)
    copies: bool = False  # operands land in a directory operand by basename
    urls: bool = False  # URL operands become relative output paths
    tar: bool = False  # old-style keys (`tar xCf D A`) and bsdtar `-W opt=value`
    # "always": every operand's subtree is changed; "recursive": only with a recursive flag
    mutator: str = ""
    recursive_short: str = ""
    recursive_long: frozenset[str] = frozenset()
    refuse: str = ""  # the whole program maps or moves a directory the guard cannot resolve


def _set(text: str) -> frozenset[str]:
    return frozenset(text.split())


TAR_LONG = _set(
    """append catenate concatenate create delete diff compare extract get list test-label update show-defaults
    check-device no-check-device listed-incremental incremental hole-detection ignore-failed-read level no-seek seek
    occurrence sparse sparse-version keep-directory-symlink keep-newer-files keep-old-files skip-old-files
    no-overwrite-dir overwrite overwrite-dir recursive-unlink unlink-first verify ignore-command-error
    no-ignore-command-error to-stdout atime-preserve clamp-mtime delay-directory-restore no-delay-directory-restore
    group group-map mode mtime owner owner-map no-same-owner no-same-permissions numeric-owner preserve-permissions
    same-permissions same-owner preserve same-order preserve-order sort acls no-acls selinux no-selinux xattrs
    no-xattrs xattrs-exclude xattrs-include touch force-local file multi-volume tape-length volno-file
    blocking-factor ignore-zeros read-full-records record-size format old-archive portability posix pax-option
    label auto-compress bzip2 compress uncompress gzip gunzip ungzip lzip lzma lzop no-auto-compress xz zstd
    add-file backup directory exclude exclude-backups exclude-caches exclude-caches-all exclude-caches-under
    exclude-ignore exclude-ignore-recursive exclude-tag exclude-tag-all exclude-tag-under exclude-vcs
    exclude-vcs-ignores exclude-from files-from null no-null unquote no-unquote verbatim-files-from
    no-verbatim-files-from anchored no-anchored ignore-case no-ignore-case wildcards no-wildcards
    wildcards-match-slash no-wildcards-match-slash no-recursion recursion one-file-system dereference
    hard-dereference starting-file newer after-date newer-mtime suffix checkpoint full-time index-file
    show-omitted-dirs show-snapshot-field-ranges show-stored-names show-transformed-names totals utc verbose
    warning interactive confirmation check-links help usage version restrict cd fast-read lrzip lz4 b64encode
    uuencode clear-nochange-fflags fflags no-fflags mac-metadata no-mac-metadata newer-than newer-mtime-than older
    older-mtime older-than older-mtime-than safe-writes no-safe-writes read-sparse no-read-sparse include quiet
    strip-components transform xform one-top-level to-command use-compress-program info-script new-volume-script
    rmt-command rsh-command checkpoint-action remove-files absolute-names"""
)
TAR_REFUSE = _set(
    """strip-components transform xform one-top-level to-command use-compress-program info-script new-volume-script
    rmt-command rsh-command checkpoint-action remove-files absolute-names"""
)
CURL_LONG = _set(
    """abstract-unix-socket alt-svc anyauth append aws-sigv4 basic ca-native cacert capath cert cert-status cert-type
    ciphers compressed compressed-ssh config connect-timeout connect-to continue-at cookie cookie-jar create-dirs
    create-file-mode crlf crlfile curves data data-ascii data-binary data-raw data-urlencode delegation digest disable
    disable-eprt disable-epsv disallow-username-in-url dns-interface dns-ipv4-addr dns-ipv6-addr dns-servers
    doh-cert-status doh-insecure doh-url dump-ca-embed dump-header ech egd-file engine etag-compare etag-save
    expect100-timeout fail fail-early fail-with-body false-start follow form form-escape form-string ftp-account
    ftp-alternative-to-user ftp-create-dirs ftp-method ftp-pasv ftp-port ftp-pret ftp-skip-pasv-ip ftp-ssl-ccc
    ftp-ssl-ccc-mode ftp-ssl-control get globoff happy-eyeballs-timeout-ms haproxy-clientip haproxy-protocol head
    header help hostpubmd5 hostpubsha256 hsts http0.9 http1.0 http1.1 http2 http2-prior-knowledge http3 http3-only
    ignore-content-length include insecure interface ip-tos ipfs-gateway ipv4 ipv6 json junk-session-cookies
    keepalive-cnt keepalive-time key key-type krb libcurl limit-rate list-only local-port location
    location-trusted login-options mail-auth mail-from mail-rcpt mail-rcpt-allowfails manual max-filesize max-redirs
    max-time metalink mptcp negotiate netrc netrc-file netrc-optional next no-alpn no-buffer no-clobber
    no-keepalive no-npn no-progress-meter no-sessionid noproxy ntlm ntlm-wb oauth2-bearer output output-dir
    parallel parallel-immediate parallel-max pass path-as-is pinnedpubkey post301 post302 post303 preproxy
    progress-bar proto proto-default proto-redir proxy proxy-anyauth proxy-basic proxy-ca-native proxy-cacert
    proxy-capath proxy-cert proxy-cert-type proxy-ciphers proxy-crlfile proxy-digest proxy-header proxy-http2
    proxy-insecure proxy-key proxy-key-type proxy-negotiate proxy-ntlm proxy-pass proxy-pinnedpubkey
    proxy-service-name proxy-ssl-allow-beast proxy-ssl-auto-client-cert proxy-tls13-ciphers proxy-tlsauthtype
    proxy-tlspassword proxy-tlsuser proxy-tlsv1 proxy-user proxy1.0 proxytunnel pubkey quote random-file range rate
    raw referer remote-header-name remote-name remote-name-all remote-time remove-on-error request request-target
    resolve retry retry-all-errors retry-connrefused retry-delay retry-max-time sasl-authzid sasl-ir service-name
    show-error show-headers silent skip-existing socks4 socks4a socks5 socks5-basic socks5-gssapi socks5-gssapi-nec
    socks5-gssapi-service socks5-hostname speed-limit speed-time ssl ssl-allow-beast ssl-auto-client-cert
    ssl-no-revoke ssl-reqd ssl-revoke-best-effort ssl-sessions sslv2 sslv3 stderr styled-output
    suppress-connect-headers tcp-fastopen tcp-nodelay telnet-option tftp-blksize tftp-no-options time-cond
    tls-earlydata tls-max tls13-ciphers tlsauthtype tlspassword tlsuser tlsv1 tlsv1.0 tlsv1.1 tlsv1.2 tlsv1.3
    tr-encoding trace trace-ascii trace-config trace-ids trace-time unix-socket upload-file url url-query use-ascii
    user user-agent variable verbose version vlan-priority write-out xattr"""
)
WGET_LONG = _set(
    """version help background execute output-file append-output debug quiet verbose no-verbose report-speed
    input-file input-metalink metalink-over-http metalink-index preferred-location force-html base config no-config
    rejected-log tries retry-connrefused retry-on-host-error retry-on-http-error output-document no-clobber no-netrc
    continue start-pos progress show-progress timestamping no-if-modified-since no-use-server-timestamps
    server-response spider timeout dns-timeout connect-timeout read-timeout wait waitretry random-wait no-proxy quota
    bind-address limit-rate no-dns-cache restrict-file-names inet4-only inet6-only prefer-family user password
    ask-password use-askpass no-iri local-encoding remote-encoding unlink xattr no-directories force-directories
    no-host-directories protocol-directories cut-dirs directory-prefix default-page adjust-extension http-user
    http-password no-http-keep-alive no-cache no-cookies load-cookies save-cookies keep-session-cookies
    ignore-length header compression max-redirect proxy-user proxy-password referer save-headers user-agent
    post-data post-file method body-data body-file content-disposition content-on-error trust-server-names
    auth-no-challenge secure-protocol https-only no-check-certificate certificate certificate-type private-key
    private-key-type ca-certificate ca-directory crl-file pinnedpubkey random-file egd-file ciphers no-hsts
    hsts-file warc-file warc-header warc-max-size warc-cdx warc-dedup no-warc-compression no-warc-digests
    no-warc-keep-log warc-tempdir ftp-user ftp-password no-remove-listing no-glob no-passive-ftp
    preserve-permissions retr-symlinks ftps-implicit ftps-resume-ssl ftps-clear-data-connection
    ftps-fallback-to-ftp recursive level delete-after convert-links convert-file-only backup-converted mirror
    page-requisites strict-comments accept reject accept-regex reject-regex regex-type domains exclude-domains
    follow-ftp follow-tags ignore-tags ignore-case span-hosts relative include-directories exclude-directories
    no-parent backups"""
)
RSYNC_LONG = _set(
    """verbose info debug stderr msgs2stderr quiet no-motd checksum archive recursive relative no-implied-dirs backup
    backup-dir suffix update inplace append append-verify dirs old-dirs mkpath links copy-links copy-unsafe-links
    safe-links munge-links copy-dirlinks keep-dirlinks hard-links perms executability chmod acls xattrs owner group
    devices copy-devices write-devices specials times atimes open-noatime crtimes omit-dir-times omit-link-times
    super fake-super sparse preallocate dry-run whole-file checksum-choice one-file-system block-size rsh
    rsync-path existing ignore-existing remove-source-files del delete delete-before delete-during delete-delay
    delete-after delete-excluded ignore-missing-args delete-missing-args ignore-errors force max-delete max-size
    min-size max-alloc partial partial-dir delay-updates prune-empty-dirs numeric-ids usermap groupmap chown
    timeout contimeout ignore-times size-only modify-window temp-dir fuzzy compare-dest copy-dest link-dest compress
    compress-choice compress-level skip-compress cvs-exclude filter exclude exclude-from include include-from
    files-from from0 old-args secluded-args trust-sender copy-as address port sockopts blocking-io outbuf stats
    8-bit-output human-readable progress itemize-changes remote-option out-format log-file log-file-format
    password-file early-input list-only bwlimit stop-after stop-at fsync write-batch only-write-batch read-batch
    protocol iconv checksum-seed ipv4 ipv6 version help no-inc-recursive"""
)
RSYNC_NO = frozenset(f"no-{o}" for o in RSYNC_LONG)
MAKE_LONG = _set(
    """always-make directory debug environment-overrides eval file makefile help ignore-errors include-dir jobs
    keep-going load-average check-symlink-times just-print dry-run recon old-file assume-old output-sync
    print-data-base question no-builtin-rules no-builtin-variables shuffle silent quiet no-silent stop
    no-keep-going touch trace version print-directory no-print-directory what-if new-file assume-new
    warn-undefined-variables jobserver-auth jobserver-style"""
)
CP_LONG = _set(
    """archive attributes-only backup copy-contents debug force interactive link dereference no-clobber
    no-dereference preserve no-preserve parents recursive reflink remove-destination sparse strip-trailing-slashes
    symbolic-link suffix target-directory no-target-directory update verbose one-file-system context
    keep-directory-symlink help version"""
)
MV_LONG = _set(
    """backup debug exchange force interactive no-clobber no-copy strip-trailing-slashes suffix target-directory
    no-target-directory update verbose context help version"""
)
LN_LONG = _set(
    """backup directory force interactive logical no-dereference physical relative symbolic suffix target-directory
    no-target-directory verbose help version"""
)
INSTALL_LONG = _set(
    """backup compare directory group mode owner preserve-timestamps strip strip-program suffix target-directory
    no-target-directory verbose preserve-context context debug help version"""
)
PATCH_LONG = _set(
    """backup prefix context directory ifdef ed remove-empty-files force fuzz get input ignore-whitespace normal
    forward output strip reject-file reverse silent quiet batch set-time unified version version-control debug
    basename-prefix suffix set-utc binary dry-run verbose posix backup-if-mismatch no-backup-if-mismatch merge
    quoting-style read-only follow-symlinks reject-format help"""
)
CPIO_LONG = _set(
    """extract create pass-through list append file format verbose make-directories preserve-modification-time
    unconditional directory no-absolute-filenames absolute-filenames null nonmatching pattern-file rename
    rename-batch-file block-size io-size dereference link quiet reset-access-time swap swap-bytes swap-halfwords
    to-stdout dot owner sparse only-verify-crc ignore-devno renumber-inodes device-independent reproducible
    force-local rsh-command message warning help usage version"""
)
RM_LONG = _set(
    "force interactive one-file-system no-preserve-root preserve-root recursive dir verbose help version"
)
CHMOD_LONG = _set(
    """changes quiet silent verbose dereference no-dereference no-preserve-root preserve-root reference recursive
    from help version"""
)

DIR_SPECS: dict[str, DirSpec] = {
    **dict.fromkeys(
        ("tar", "gtar", "bsdtar"),
        DirSpec(
            known_short=ANY,
            known_long=TAR_LONG,
            value_short="fCbFgHIKLNTVXWs",
            dir_short="C",
            dir_long=frozenset(("directory", "cd")),
            refuse_short="sIFP",
            refuse_long=TAR_REFUSE,
            tar=True,
            names_from_input=True,
            extract_short="x",
            extract_long=frozenset(("extract", "get")),
        ),
    ),
    "env": DirSpec(
        known_short="i0uCSv",
        known_long=_set(
            """ignore-environment null unset chdir split-string debug block-signal default-signal ignore-signal
            list-signal-handling help version"""
        ),
        value_short="uCS",
        value_long=_set("unset chdir split-string"),
        dir_short="C",
        dir_long=frozenset(("chdir",)),
        refuse_short="S",
        refuse_long=frozenset(("split-string",)),
        stop_at_operand=True,
    ),
    "curl": DirSpec(
        known_short=ANY,
        known_long=CURL_LONG,
        value_short="K",
        dir_long=frozenset(("output-dir",)),
        refuse_short="K",  # a config file sets options (an output directory included) the guard cannot read
        refuse_long=frozenset(("config",)),
        abbrev=False,
        urls=True,
    ),
    "wget": DirSpec(
        known_short=ANY,
        known_long=WGET_LONG,
        value_short="eoaiBtOTwQPlADRXIUY",
        dir_short="P",
        dir_long=frozenset(("directory-prefix",)),
        refuse_short="e",
        refuse_long=frozenset(("execute", "cut-dirs", "config")),
        urls=True,
    ),
    "rsync": DirSpec(
        known_short=ANY,
        known_long=RSYNC_LONG | RSYNC_NO,
        value_short="BeTMfF",
        dir_short="T",
        dir_long=frozenset(
            ("backup-dir", "partial-dir", "temp-dir", "compare-dest", "copy-dest", "link-dest")
        ),
        refuse_short="e",
        refuse_long=frozenset(("rsh",)),
        abbrev=False,
        copies=True,
        mutator="always",
    ),
    "git": DirSpec(
        known_short="vhpPCc",
        known_long=_set(
            """version help html-path man-path info-path paginate no-pager no-replace-objects no-lazy-fetch
            no-optional-locks no-advice bare git-dir work-tree namespace config-env exec-path list-cmds
            literal-pathspecs glob-pathspecs noglob-pathspecs icase-pathspecs attr-source super-prefix"""
        ),
        value_short="Cc",
        value_long=_set(
            "git-dir work-tree namespace config-env attr-source super-prefix exec-path"
        ),
        dir_short="C",
        dir_long=frozenset(("work-tree", "git-dir")),
        abbrev=False,
        stop_at_operand=True,
        config_short="c",
    ),
    **dict.fromkeys(
        ("npm", "npx", "pnpm", "yarn"),
        DirSpec(
            known_short=ANY,
            value_short="C",
            dir_short="C",
            dir_long=frozenset(("prefix", "dir", "cwd")),
            abbrev=False,
            open_options=True,
        ),
    ),
    **dict.fromkeys(
        ("make", "gmake"),
        DirSpec(
            known_short=ANY,
            known_long=MAKE_LONG,
            value_short="CfIjloOW",
            dir_short="C",
            dir_long=frozenset(("directory",)),
            refuse_long=frozenset(("eval",)),
        ),
    ),
    "unzip": DirSpec(known_short=ANY, value_short="dP", dir_short="d", names_from_input=True),
    **dict.fromkeys(
        ("7z", "7za", "7zr"),
        DirSpec(
            known_short=ANY,
            value_short="o",
            dir_short="o",
            names_from_input=True,
            extract_operands=frozenset(("x", "e")),
        ),
    ),
    "cp": DirSpec(
        known_short="abdfHilLnPpRrsStTuvxZ",
        known_long=CP_LONG,
        value_short="St",
        dir_short="t",
        dir_long=frozenset(("target-directory",)),
        copies=True,
        mutator="recursive",
        recursive_short="raR",
        recursive_long=frozenset(("recursive", "archive")),
    ),
    "mv": DirSpec(
        known_short="bfinSTtuvZ",
        known_long=MV_LONG,
        value_short="St",
        dir_short="t",
        dir_long=frozenset(("target-directory",)),
        copies=True,
        mutator="always",
    ),
    "ln": DirSpec(
        known_short="bdFfinLPrsStTv",
        known_long=LN_LONG,
        value_short="St",
        dir_short="t",
        dir_long=frozenset(("target-directory",)),
        copies=True,
    ),
    "install": DirSpec(
        known_short="bcCdDgmopsStTvZ",
        known_long=INSTALL_LONG,
        value_short="gmoSt",
        dir_short="t",
        dir_long=frozenset(("target-directory",)),
        refuse_long=frozenset(("strip-program",)),
        copies=True,
    ),
    "scp": DirSpec(
        known_short=ANY,
        value_short="cDFiJloPSX",
        refuse_short="SoF",
        copies=True,
        mutator="recursive",
        recursive_short="r",
    ),
    "mktemp": DirSpec(
        known_short="dqupt",
        known_long=_set("directory dry-run quiet suffix tmpdir help version"),
        value_short="p",
        dir_short="p",
        dir_long=frozenset(("tmpdir",)),
    ),
    "patch": DirSpec(
        known_short="bBcdDeEfFgilnNopRrstTuvVxYzZ",
        known_long=PATCH_LONG,
        value_short="BdDFgiopVxYzr",
        dir_short="d",
        dir_long=frozenset(("directory",)),
        names_from_input=True,
    ),
    "cpio": DirSpec(
        known_short=ANY,
        known_long=CPIO_LONG,
        value_short="DFHIOCEMR",
        dir_short="D",
        dir_long=frozenset(("directory",)),
        refuse_long=frozenset(("rsh-command",)),
        names_from_input=True,
        extract_short="ip",
        extract_long=frozenset(("extract", "pass-through")),
    ),
    "rm": DirSpec(
        known_short="fiIrRdv",
        known_long=RM_LONG,
        mutator="recursive",
        recursive_short="rR",
        recursive_long=frozenset(("recursive",)),
    ),
    **dict.fromkeys(
        ("chmod", "chown", "chgrp"),
        DirSpec(
            known_short=ANY,  # `chmod -x f`: a mode, not an option
            known_long=CHMOD_LONG,
            mutator="recursive",
            recursive_short="R",
            recursive_long=frozenset(("recursive",)),
        ),
    ),
    **dict.fromkeys(
        ("robocopy", "xcopy", "icacls", "takeown", "attrib"),
        DirSpec(known_short=ANY, mutator="always"),
    ),
    "subst": DirSpec(refuse="`subst` maps a drive letter to a directory"),
}
# cmd.exe builtins that delete a tree.
CMD_SPECS: dict[str, DirSpec] = dict.fromkeys(
    ("rd", "rmdir", "del", "erase"), DirSpec(known_short=ANY, mutator="always")
)


@dataclass(frozen=True)
class PsSpec:
    """A cmdlet's parameters: every name (and alias) it accepts, which are switches, and the roles of some."""

    params: frozenset[str]
    switches: frozenset[str] = frozenset()
    positional: tuple[str, ...] = ()  # canonical parameter for each positional slot
    dirs: frozenset[str] = frozenset()  # values that are a base directory
    # values that name the item itself (path parts, mutation targets)
    paths: frozenset[str] = frozenset()
    joins: tuple[str, ...] = ()  # (base, child...) parameters joined into one path
    rename: bool = False  # Rename-Item: dirname(Path) joined with NewName
    copies: bool = False
    mutator: str = ""  # "always" or "recursive" (with the `recurse` switch)
    refuse: str = ""
    aliases: tuple[tuple[str, str], ...] = ()  # (alias, canonical)


COMMON = _set(
    """verbose debug erroraction warningaction informationaction errorvariable warningvariable informationvariable
    outvariable outbuffer pipelinevariable whatif confirm progressaction vb db ea wa infa ev wv iv ov ob pv wi cf
    proga"""
)
COMMON_SWITCHES = _set("verbose debug whatif confirm vb db wi cf")
_PATH_ALIASES = (("pspath", "literalpath"), ("lp", "literalpath"))
_LOCATION = PsSpec(
    params=_set("path literalpath pspath lp passthru stackname") | COMMON,
    switches=_set("passthru") | COMMON_SWITCHES,
    positional=("path",),
    dirs=_set("path literalpath"),
    aliases=_PATH_ALIASES,
)
PS_SPECS: dict[str, PsSpec] = {
    **dict.fromkeys(("set-location", "sl", "cd", "chdir", "push-location", "pushd"), _LOCATION),
    **dict.fromkeys(
        ("start-process", "start", "saps"),
        PsSpec(
            params=_set(
                """filepath path argumentlist args credential workingdirectory loaduserprofile lup nonewwindow nnw
                passthru redirectstandarderror rse redirectstandardinput rsi redirectstandardoutput rso windowstyle
                wait usenewenvironment verb environment"""
            )
            | COMMON,
            switches=_set("loaduserprofile lup nonewwindow nnw passthru wait usenewenvironment")
            | COMMON_SWITCHES,
            positional=("filepath", "argumentlist"),
            dirs=_set("workingdirectory"),
            aliases=(
                ("path", "filepath"),
                ("args", "argumentlist"),
                ("lup", "loaduserprofile"),
                ("nnw", "nonewwindow"),
            ),
        ),
    ),
    **dict.fromkeys(
        ("start-job", "sajb", "start-threadjob"),
        PsSpec(
            params=_set(
                """name scriptblock command credential filepath literalpath pspath authentication
                initializationscript workingdirectory runas32 psversion inputobject argumentlist args
                definitionname definitionpath type throttlelimit streaminghost"""
            )
            | COMMON,
            switches=_set("runas32") | COMMON_SWITCHES,
            positional=("scriptblock",),
            dirs=_set("workingdirectory"),
        ),
    ),
    **dict.fromkeys(
        ("copy-item", "cpi", "copy", "cp"),
        PsSpec(
            params=_set(
                """path literalpath pspath lp destination container force filter include exclude recurse passthru
                credential fromsession tosession"""
            )
            | COMMON,
            switches=_set("container force recurse passthru") | COMMON_SWITCHES,
            positional=("path", "destination"),
            paths=_set("path literalpath destination"),
            copies=True,
            mutator="recursive",
            aliases=_PATH_ALIASES,
        ),
    ),
    **dict.fromkeys(
        ("move-item", "mi", "move", "mv"),
        PsSpec(
            params=_set(
                "path literalpath pspath lp destination force filter include exclude passthru credential"
            )
            | COMMON,
            switches=_set("force passthru") | COMMON_SWITCHES,
            positional=("path", "destination"),
            paths=_set("path literalpath destination"),
            copies=True,
            mutator="always",
            aliases=_PATH_ALIASES,
        ),
    ),
    **dict.fromkeys(
        ("remove-item", "ri", "rm", "rmdir", "del", "erase", "rd"),
        PsSpec(
            params=_set(
                "path literalpath pspath lp filter include exclude recurse force credential stream"
            )
            | COMMON,
            switches=_set("recurse force") | COMMON_SWITCHES,
            positional=("path",),
            paths=_set("path literalpath"),
            mutator="always",
            aliases=_PATH_ALIASES,
        ),
    ),
    "expand-archive": PsSpec(
        params=_set("path literalpath pspath lp destinationpath force passthru") | COMMON,
        switches=_set("force passthru") | COMMON_SWITCHES,
        positional=("path", "destinationpath"),
        dirs=_set("destinationpath"),
        paths=_set("destinationpath"),  # members land below it by names the guard cannot read
        mutator="always",
        aliases=_PATH_ALIASES,
    ),
    **dict.fromkeys(
        ("new-item", "ni"),
        PsSpec(
            params=_set("path name itemtype type value target force credential") | COMMON,
            switches=_set("force") | COMMON_SWITCHES,
            positional=("path",),
            joins=("path", "name"),
            aliases=(("type", "itemtype"), ("target", "value")),
        ),
    ),
    "join-path": PsSpec(
        params=_set("path childpath additionalchildpath resolve credential") | COMMON,
        switches=_set("resolve") | COMMON_SWITCHES,
        positional=("path", "childpath", "additionalchildpath"),
        joins=("path", "childpath", "additionalchildpath"),
    ),
    **dict.fromkeys(
        ("rename-item", "ren", "rni"),
        PsSpec(
            params=_set("path literalpath pspath lp newname force passthru credential") | COMMON,
            switches=_set("force passthru") | COMMON_SWITCHES,
            positional=("path", "newname"),
            rename=True,
            aliases=_PATH_ALIASES,
        ),
    ),
    **dict.fromkeys(
        ("new-psdrive", "ndr", "mount"),
        PsSpec(params=frozenset(), refuse="`New-PSDrive` maps a drive to a directory"),
    ),
    **dict.fromkeys(
        ("set-alias", "sal", "new-alias", "nal", "import-alias", "ipal"),
        PsSpec(
            params=frozenset(),
            refuse="an alias defined in the command can rename a directory-changing cmdlet",
        ),
    ),
}

# Environment variables a program reads as options, or as the base of relative paths or `~`: any set, export, unset
# or read-into is refused. DIR_ENV_NAMES are plain directories: a literal assignment joins the cwd candidates.
BASE_ENV_NAMES = (
    "TAR_OPTIONS", "CDPATH", "HOME", "OLDPWD", "PWD", "MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "WGETRC",
    "CURL_HOME", "XDG_CONFIG_HOME", "UNZIP", "UNZIPOPT", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "GIT_DIR",
    "GIT_WORK_TREE", "npm_config_prefix", "PIP_TARGET", "BASHOPTS", "SHELLOPTS", "GZIP", "BZIP2", "XZ_OPT",
    "XZ_DEFAULTS", "ZIPOPT", "GREP_OPTIONS", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM", "CURL_CA_BUNDLE",
)  # fmt: skip
DIR_ENV_NAMES = ("TMPDIR", "TEMP", "TMP")
# bash shell options that only change globbing or error handling (never what `cd` or a name resolves to).
SHOPT_ALLOWED = _set(
    "extglob dotglob globstar nullglob failglob nocaseglob nocasematch lastpipe inherit_errexit globasciiranges xpg_echo"
)
SET_O_ALLOWED = _set(
    "errexit nounset pipefail xtrace verbose noclobber noglob errtrace functrace noexec"
)
SET_LETTERS_ALLOWED = "euxvnfCET"

# .NET static members a PowerShell command may call. Each one acts only on literal arguments the guard judges, or
# computes a value that is not a path. Anything else of `[Type]::Member` is refused. Directory setters and path
# composition are handled separately (literal values become candidates or joined words).
DOTNET_ALL = ANY
DOTNET_ALLOWED: dict[str, frozenset[str] | str] = {
    "io.file": _set(
        """readalltext readalllines readallbytes readlines writealltext writealllines writeallbytes appendalltext
        appendalllines exists getlastwritetime getlastwritetimeutc getcreationtime getattributes copy move delete"""
    ),
    "io.directory": _set(
        """exists createdirectory getfiles getdirectories getfilesystementries enumeratefiles enumeratedirectories
        enumeratefilesystementries getlastwritetime"""
    ),
    "io.path": _set(
        """getfilename getfilenamewithoutextension getextension hasextension directoryseparatorchar
        altdirectoryseparatorchar pathseparator getinvalidfilenamechars getinvalidpathchars ispathrooted"""
    ),
    "math": DOTNET_ALL,
    "convert": DOTNET_ALL,
    "bitconverter": DOTNET_ALL,
    "timespan": DOTNET_ALL,
    "char": DOTNET_ALL,
    "datetime": _set("now utcnow today parse parseexact tryparse minvalue maxvalue fromfiletime"),
    "datetimeoffset": _set("now utcnow"),
    "guid": _set("newguid parse empty"),
    "text.encoding": _set("utf8 ascii unicode default utf32 bigendianunicode getencoding"),
    "string": _set("join format isnullorempty isnullorwhitespace concat empty compare equals"),
    **dict.fromkeys(
        ("int", "int32", "int64", "long", "double", "decimal", "single", "byte", "bool", "boolean"),
        _set("parse tryparse maxvalue minvalue"),
    ),
    "environment": _set(
        "newline machinename processorcount osversion is64bitprocess is64bitoperatingsystem tickcount tickcount64 version"
    ),
    "console": _set("writeline write error out outputencoding"),
    **dict.fromkeys(
        ("regex", "text.regularexpressions.regex"),
        _set("match matches replace escape unescape split ismatch"),
    ),
    "diagnostics.stopwatch": _set("startnew gettimestamp frequency"),
    "uri": _set("escapedatastring unescapedatastring"),
    "net.webutility": _set("htmlencode htmldecode urlencode urldecode"),
    "threading.thread": _set("sleep"),
}
# (type, member) pairs that set the process directory: a literal argument becomes a candidate.
DOTNET_CWD_SETTERS = frozenset(
    (
        ("environment", "currentdirectory"),
        ("environment", "set_currentdirectory"),
        ("io.directory", "setcurrentdirectory"),
    )
)
# (type, member) pairs that compose a path from parts: literal parts are joined and judged.
DOTNET_JOINS = frozenset((("io.path", "combine"), ("io.path", "join"), ("io.path", "getfullpath")))

# find actions that run or act on each found path, and the ones that also change directory.
FIND_ACTIONS = frozenset(("-exec", "-ok", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"))
FIND_DIR_ACTIONS = frozenset(("-execdir", "-okdir"))
