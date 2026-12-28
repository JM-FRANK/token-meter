use super::*;
use libc::{
    IN_CLOSE_WRITE, IN_CREATE, IN_IGNORED, IN_ISDIR, IN_MODIFY, IN_MOVED_TO, IN_Q_OVERFLOW,
};
use std::{
    collections::{BTreeSet, HashMap},
    ffi::{CString, OsStr},
    io::{Read, Write},
    os::{
        fd::{AsRawFd, FromRawFd},
        unix::ffi::OsStrExt,
    },
    time::Duration,
};

struct Monitor {
    fd: File,
    dirs: HashMap<i32, PathBuf>,
    roots: Vec<(&'static str, PathBuf)>,
    home: PathBuf,
    pending: BTreeSet<PathBuf>,
}
impl Monitor {
    fn add(&mut self, path: &Path) -> Result<()> {
        let p = CString::new(path.as_os_str().as_bytes())?;
        let wd = unsafe {
            libc::inotify_add_watch(
                self.fd.as_raw_fd(),
                p.as_ptr(),
                IN_CREATE
                    | IN_MODIFY
                    | IN_MOVED_TO
                    | IN_CLOSE_WRITE
                    | libc::IN_ONLYDIR
                    | libc::IN_DONT_FOLLOW,
            )
        };
        if wd < 0 {
            return Err(std::io::Error::last_os_error().into());
        }
        self.dirs.insert(wd, path.into());
        Ok(())
    }
    fn source(&self, p: &Path) -> Option<Source> {
        let name = p.file_name()?.to_str()?;
        for (tool, root) in &self.roots {
            let rel = p.strip_prefix(root).ok();
            let yes = match *tool {
                "Codex" => {
                    name.ends_with(".jsonl")
                        && rel.is_some_and(|x| {
                            x.starts_with("sessions") || x.starts_with("archived_sessions")
                        })
                }
                "Claude" => {
                    (rel.is_some_and(|x| x.starts_with("projects")) && name.ends_with(".jsonl"))
                        || (name == ".claude.json"
                            && (p.parent() == Some(root) || p.parent() == Some(&self.home)))
                        || (name.starts_with(".claude.json.backup.")
                            && rel.is_some_and(|x| x.starts_with("backups")))
                }
                _ => {
                    (name.ends_with(".db") && rel.is_some_and(|x| x.starts_with("conversations")))
                        || (name.starts_with("cli-")
                            && name.ends_with(".log")
                            && rel.is_some_and(|x| x.starts_with("log")))
                }
            };
            if yes {
                let stem = p.file_stem()?.to_str()?;
                let sid = if *tool == "Codex" {
                    stem.get(stem.len().saturating_sub(36)..).unwrap_or(stem)
                } else {
                    stem
                };
                return Some(Source {
                    path: p.into(),
                    root: root.clone(),
                    tool,
                    sid: sid.into(),
                });
            }
        }
        None
    }
    fn queue(&mut self, mut path: PathBuf) {
        if let Some(db) = path.to_str().and_then(|p| p.strip_suffix(".db-wal")) {
            // A read-only SQLite connection may open and close the WAL writable.
            // Empty sidecars contain no committed data.
            if !path.metadata().is_ok_and(|m| m.len() > 0) {
                return;
            }
            path = PathBuf::from(format!("{db}.db"));
        }
        if self.source(&path).is_some() {
            self.pending.insert(path);
        }
    }
    fn scan(&mut self, path: &Path) -> Result<()> {
        if !path.is_dir() || path.is_symlink() {
            return Ok(());
        }
        self.add(path)?;
        for item in fs::read_dir(path)? {
            let item = item?;
            let kind = item.file_type()?;
            if kind.is_dir() {
                self.scan(&item.path())?
            } else if kind.is_file() {
                self.queue(item.path())
            }
        }
        Ok(())
    }
    fn setup(&mut self) -> Result<()> {
        let home = self.home.clone();
        self.add(&home)?;
        self.queue(home.join(".claude.json"));
        for (tool, root) in self.roots.clone() {
            if !root.is_dir() {
                if let Some(parent) = root.ancestors().find(|a| a.is_dir()) {
                    self.add(parent)?
                }
                continue;
            }
            self.add(&root)?;
            let children = match tool {
                "Codex" => ["sessions", "archived_sessions"],
                "Claude" => {
                    self.queue(root.join(".claude.json"));
                    ["projects", "backups"]
                }
                _ => ["conversations", "log"],
            };
            for child in children {
                self.scan(&root.join(child))?
            }
        }
        Ok(())
    }
    fn new_dir(&mut self, path: &Path) -> Result<()> {
        for (tool, root) in &self.roots {
            if root.starts_with(path) {
                return self.setup();
            }
            if let Ok(rel) = path.strip_prefix(root) {
                let follow = match *tool {
                    "Codex" => rel.starts_with("sessions") || rel.starts_with("archived_sessions"),
                    "Claude" => rel.starts_with("projects") || rel.starts_with("backups"),
                    _ => rel.starts_with("conversations") || rel.starts_with("log"),
                };
                if follow {
                    return self.scan(path);
                }
            }
        }
        Ok(())
    }
    fn receive(&mut self) -> Result<()> {
        let mut buf = [0u8; 65536];
        let len = self.fd.read(&mut buf)?;
        let mut pos = 0;
        while pos + 16 <= len {
            let event = unsafe {
                std::ptr::read_unaligned(buf[pos..].as_ptr().cast::<libc::inotify_event>())
            };
            pos += std::mem::size_of::<libc::inotify_event>();
            let name = &buf[pos..pos + event.len as usize];
            pos += name.len();
            if event.mask & IN_Q_OVERFLOW != 0 {
                self.setup()?;
                continue;
            }
            if event.mask & IN_IGNORED != 0 {
                self.dirs.remove(&event.wd);
                continue;
            }
            if let Some(dir) = self.dirs.get(&event.wd) {
                let path = dir.join(OsStr::from_bytes(
                    name.split(|&b| b == 0).next().unwrap_or_default(),
                ));
                if event.mask & IN_ISDIR != 0 {
                    if event.mask & (IN_CREATE | IN_MOVED_TO) != 0 {
                        self.new_dir(&path)?
                    }
                } else {
                    if event.mask & IN_CLOSE_WRITE != 0
                        && path
                            .to_str()
                            .is_some_and(|x| x.ends_with(".db-wal") || x.ends_with(".db"))
                    {
                        continue;
                    }
                    self.queue(path)
                }
            }
        }
        Ok(())
    }
    fn drain(&mut self, db: &Connection) -> Result<()> {
        for p in std::mem::take(&mut self.pending) {
            if !p.is_file() {
                continue;
            }
            let Some(src) = self.source(&p) else { continue };
            if src.ingest(db).is_err() {
                std::thread::sleep(Duration::from_millis(150));
                if p.is_file()
                    && let Err(err) = src.ingest(db)
                {
                    let kind = if err.is::<rusqlite::Error>() {
                        "SQLite"
                    } else if err.is::<serde_json::Error>() {
                        "JSON"
                    } else {
                        "I/O"
                    };
                    eprintln!("{} read failed ({kind})", src.tool);
                    db.execute(
                        "INSERT OR REPLACE INTO issues VALUES(?,?)",
                        params![p.to_str(), format!("{} 读取失败 ({kind})", src.tool)],
                    )?;
                }
            }
        }
        db.execute_batch("PRAGMA shrink_memory;")?;
        unsafe {
            libc::malloc_trim(0);
        }
        Ok(())
    }
}
// Called at startup and after activity. No timer or periodic log walk.
// The helper lives next to the installed binary, never in a client project.
fn maintain(db: &Connection, checked: &mut i64) {
    let Ok(elapsed) = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH) else {
        return;
    };
    let day = elapsed.as_secs() as i64 / 86400;
    if *checked >= day {
        return;
    }
    *checked = day;
    let Ok(bin) = env::current_exe() else { return };
    let helper = bin.with_file_name("token-meter");
    if !helper.is_file() || env::current_dir().ok().as_deref() != bin.parent() {
        return;
    }
    let due = db.query_row(
        "SELECT NOT EXISTS(SELECT 1 FROM retention WHERE id=1 AND cutoff>=?)",
        [(day - 90) * 86400],
        |r| r.get::<_, bool>(0),
    );
    if matches!(due, Ok(false)) {
        return;
    }
    let ok = std::process::Command::new("python3")
        .args(["-E", "-s", "-B"])
        .arg(helper)
        .args(["retention", "--auto"])
        .stdin(std::process::Stdio::null())
        .status()
        .is_ok_and(|s| s.success());
    if ok {
        let _ = db.execute("DELETE FROM issues WHERE path=':retention:'", []);
    } else {
        eprintln!("Automatic retention failed; run ./token-meter retention --apply");
        let _=db.execute("INSERT OR REPLACE INTO issues VALUES(':retention:', '自动归档失败，请检查磁盘和 Python 环境')",[]);
    }
}

pub fn run(
    db: Connection,
    roots: Vec<(&'static str, PathBuf)>,
    watch: bool,
    guard: &mut File,
) -> Result<()> {
    let fd = unsafe { libc::inotify_init1(libc::IN_CLOEXEC) };
    if fd < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let mut mon = Monitor {
        fd: unsafe { File::from_raw_fd(fd) },
        dirs: HashMap::new(),
        roots,
        home: env::var("HOME")?.into(),
        pending: BTreeSet::new(),
    };
    mon.setup()?;
    mon.drain(&db)?;
    let mut checked = -1;
    if watch {
        maintain(&db, &mut checked);
    }
    let issues: i64 = db.query_row("SELECT count(*) FROM issues", [], |r| r.get(0))?;
    println!("ready watches={} issues={issues}", mon.dirs.len());
    if !watch {
        return Ok(());
    }
    writeln!(guard, "{}", std::process::id())?;
    loop {
        mon.receive()?;
        if !mon.pending.is_empty() {
            std::thread::sleep(Duration::from_millis(180));
            mon.drain(&db)?;
            maintain(&db, &mut checked);
        }
    }
}
