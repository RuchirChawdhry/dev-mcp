// Catalog Git files in SQLite without parsing source languages.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"

	_ "modernc.org/sqlite"
)

const maxFile = 512 * 1024
const maxBytes = 64 * 1024 * 1024
const maxFiles = 10000

type project struct {
	ID      string
	Root    string
	Exclude []string
	Force   bool
}
type signature struct {
	ID, Mtime, Size int64
	Digest          string
}
type source struct {
	Path, Language, Digest, Text string
	Mtime, Size                  int64
}
type result struct {
	Project                                     string
	Added, Updated, Unchanged, Deleted, Skipped int
	Complete                                    bool
}

var languages = map[string]string{
	".py": "python", ".pyi": "python", ".js": "javascript", ".jsx": "javascript",
	".mjs": "javascript", ".cjs": "javascript", ".ts": "typescript", ".tsx": "typescript",
	".mts": "typescript", ".cts": "typescript", ".svelte": "svelte", ".vue": "vue",
	".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp",
	".hxx": "cpp", ".rs": "rust", ".go": "go", ".kt": "kotlin", ".kts": "kotlin",
	".java": "java", ".cs": "csharp", ".lua": "lua", ".ps1": "powershell", ".psm1": "powershell",
	".psd1": "powershell", ".sh": "shell", ".sql": "sql", ".html": "html", ".css": "css",
	".scss": "css", ".md": "markdown", ".toml": "toml", ".yml": "yaml", ".yaml": "yaml",
	".json": "json", ".cmake": "cmake", ".txt": "text",
}
var excluded = map[string]bool{
	"node_modules": true, "vendor": true, "dist": true, "build": true, "target": true,
	"__pycache__": true, "coverage": true, "reports": true, "test-results": true,
	"playwright-report": true, "screenshots": true, "data": true, "secrets": true,
}

// Convert the supported fnmatch wildcards to path-wide patterns.
func pattern(glob string) *regexp.Regexp {
	var b strings.Builder
	b.WriteString("^")
	for _, ch := range glob {
		switch ch {
		case '*':
			b.WriteString(".*")
		case '?':
			b.WriteString(".")
		default:
			b.WriteString(regexp.QuoteMeta(string(ch)))
		}
	}
	b.WriteString("$")
	return regexp.MustCompile(b.String())
}

// Exclude generated, hidden and credential-like paths before reading.
func allowed(name string, excludes []*regexp.Regexp) bool {
	if name == "" || filepath.IsAbs(name) {
		return false
	}
	parts := strings.Split(filepath.ToSlash(name), "/")
	for _, part := range parts {
		if part == "" || strings.HasPrefix(part, ".") || excluded[strings.ToLower(part)] {
			return false
		}
	}
	lower := strings.ToLower(parts[len(parts)-1])
	for _, word := range []string{"secret", "credential", "private_key", "private-key", "password"} {
		if strings.Contains(lower, word) {
			return false
		}
	}
	for _, suffix := range []string{".lock", ".min.js", ".min.css", ".pem", ".key"} {
		if strings.HasSuffix(lower, suffix) {
			return false
		}
	}
	if lower == "pnpm-lock.yaml" || lower == "package-lock.json" {
		return false
	}
	for _, p := range excludes {
		if p.MatchString(name) {
			return false
		}
	}
	return true
}

// Obtain Git's tracked and nonignored untracked inventory without hooks.
func gitFiles(root string) ([]string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "git", "-c", "core.fsmonitor=false", "ls-files", "-z", "--cached", "--others", "--exclude-standard")
	cmd.Dir = root
	for _, v := range os.Environ() {
		if !strings.HasPrefix(v, "GIT_") {
			cmd.Env = append(cmd.Env, v)
		}
	}
	cmd.Env = append(cmd.Env, "GIT_OPTIONAL_LOCKS=0", "GIT_TERMINAL_PROMPT=0")
	pipe, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		return nil, err
	}
	raw, err := io.ReadAll(io.LimitReader(pipe, 32*1024*1024+1))
	if err != nil || len(raw) > 32*1024*1024 {
		_ = cmd.Process.Kill()
		_ = cmd.Wait()
		return nil, fmt.Errorf("git inventory exceeds limit or failed")
	}
	if err = cmd.Wait(); err != nil {
		return nil, err
	}
	return strings.Split(string(raw), "\x00"), nil
}

// Reject symlink traversals and nonregular files before opening source.
func safeFile(root, name string) (string, os.FileInfo, error) {
	path := filepath.Join(root, filepath.FromSlash(name))
	rel, err := filepath.Rel(root, path)
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(os.PathSeparator)) {
		return "", nil, fmt.Errorf("path escapes root")
	}
	actual, err := filepath.EvalSymlinks(path)
	if err != nil {
		return "", nil, err
	}
	if actual != path {
		return "", nil, fmt.Errorf("symlink path")
	}
	info, err := os.Lstat(path)
	if err != nil {
		return "", nil, err
	}
	if !info.Mode().IsRegular() || info.Size() > maxFile {
		return "", nil, fmt.Errorf("unsupported file")
	}
	return path, info, nil
}

// Read and hash a stable UTF-8 snapshot for lexical indexing and workers.
func readSource(root, name, lang string) (source, error) {
	path, info, err := safeFile(root, name)
	if err != nil {
		return source{}, err
	}
	file, err := os.Open(path)
	if err != nil {
		return source{}, err
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, maxFile+1))
	if err != nil {
		return source{}, err
	}
	end, err := file.Stat()
	if err != nil || !os.SameFile(info, end) || end.ModTime() != info.ModTime() || int64(len(data)) != info.Size() || len(data) > maxFile || bytes.IndexByte(data, 0) >= 0 || !utf8.Valid(data) {
		return source{}, fmt.Errorf("unstable or binary source")
	}
	digest := sha256.Sum256(data)
	return source{Path: name, Language: lang, Digest: hex.EncodeToString(digest[:]), Text: strings.TrimPrefix(string(data), "\ufeff"), Mtime: info.ModTime().UnixNano(), Size: info.Size()}, nil
}

// Load prior signatures so unchanged files need no source reads.
func previous(db *sql.DB, id string) (map[string]signature, error) {
	rows, err := db.Query("SELECT id,path,mtime_ns,size,digest FROM files WHERE project_id=?", id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	old := map[string]signature{}
	for rows.Next() {
		var name string
		var sig signature
		if err = rows.Scan(&sig.ID, &name, &sig.Mtime, &sig.Size, &sig.Digest); err != nil {
			return nil, err
		}
		old[name] = sig
	}
	return old, rows.Err()
}

// Replace file content and queue analysis in the same transaction.
func writeSource(tx *sql.Tx, id string, s source) error {
	var fileID int64
	err := tx.QueryRow("INSERT INTO files(project_id,path,mtime_ns,size,digest,language) VALUES(?,?,?,?,?,?) ON CONFLICT(project_id,path) DO UPDATE SET mtime_ns=excluded.mtime_ns,size=excluded.size,digest=excluded.digest,language=excluded.language RETURNING id", id, s.Path, s.Mtime, s.Size, s.Digest, s.Language).Scan(&fileID)
	if err != nil {
		return err
	}
	for _, table := range []string{"chunks", "symbols", "ast_refs", "analysis_details", "analysis_jobs"} {
		if _, err = tx.Exec("DELETE FROM "+table+" WHERE file_id=?", fileID); err != nil {
			return err
		}
	}
	lines := strings.Split(strings.ReplaceAll(s.Text, "\r\n", "\n"), "\n")
	if len(lines) > 0 && lines[len(lines)-1] == "" {
		lines = lines[:len(lines)-1]
	}
	for i := 0; i < len(lines); i += 40 {
		end := i + 40
		if end > len(lines) {
			end = len(lines)
		}
		if _, err = tx.Exec("INSERT INTO chunks(file_id,line,text) VALUES(?,?,?)", fileID, i+1, strings.Join(lines[i:end], "\n")); err != nil {
			return err
		}
	}
	_, err = tx.Exec("INSERT INTO analysis_jobs(file_id,digest,language,state,updated_at) VALUES(?,?,?,'queued',?)", fileID, s.Digest, s.Language, float64(time.Now().UnixMilli())/1000)
	return err
}

// Reconcile one repository without holding a write lock while reading files.
func catalog(db *sql.DB, p project) (result, error) {
	out := result{Project: p.ID, Complete: true}
	paths, err := gitFiles(p.Root)
	if err != nil {
		return out, err
	}
	old, err := previous(db, p.ID)
	if err != nil {
		return out, err
	}
	patterns := []*regexp.Regexp{}
	for _, e := range p.Exclude {
		if strings.Contains(e, "[") {
			return out, fmt.Errorf("character-class exclusions require migration to * or ?; refusing to index")
		}
		patterns = append(patterns, pattern(e))
	}
	seen := map[string]bool{}
	changed := []source{}
	remove := []int64{}
	metadata := []source{}
	total := int64(0)
	count := 0
	for pos, name := range paths {
		if pos >= 100000 || count >= maxFiles {
			out.Complete = false
			break
		}
		if !allowed(name, patterns) || seen[name] {
			continue
		}
		seen[name] = true
		lang := languages[strings.ToLower(filepath.Ext(name))]
		if filepath.Base(name) == "CMakeLists.txt" {
			lang = "cmake"
		}
		if lang == "" {
			continue
		}
		path, info, e := safeFile(p.Root, name)
		_ = path
		prior, exists := old[name]
		if e != nil {
			out.Skipped++
			if exists {
				remove = append(remove, prior.ID)
			}
			delete(old, name)
			continue
		}
		if total+info.Size() > maxBytes {
			out.Complete = false
			break
		}
		total += info.Size()
		count++
		delete(old, name)
		if exists && !p.Force && prior.Size == info.Size() && prior.Mtime == info.ModTime().UnixNano() {
			out.Unchanged++
			continue
		}
		s, e := readSource(p.Root, name, lang)
		if e != nil {
			out.Skipped++
			if exists {
				remove = append(remove, prior.ID)
			}
			continue
		}
		if exists && prior.Digest == s.Digest && !p.Force {
			metadata = append(metadata, s)
			out.Unchanged++
			continue
		}
		changed = append(changed, s)
		if exists {
			out.Updated++
		} else {
			out.Added++
		}
	}
	for name, sig := range old {
		_, _, e := safeFile(p.Root, name)
		if out.Complete || !allowed(name, patterns) || e != nil {
			remove = append(remove, sig.ID)
		}
	}
	tx, err := db.Begin()
	if err != nil {
		return out, err
	}
	defer tx.Rollback()
	now := float64(time.Now().UnixMilli()) / 1000
	warnings := "[]"
	if !out.Complete {
		warnings = "[\"Catalog limit reached; unseen prior entries retained\"]"
	}
	if _, err = tx.Exec("INSERT INTO indexed_projects VALUES(?,?,?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET root=excluded.root,indexed_at=excluded.indexed_at,complete=excluded.complete,skipped=excluded.skipped,warnings=excluded.warnings", p.ID, p.Root, now, out.Complete, out.Skipped, warnings); err != nil {
		return out, err
	}
	for _, id := range remove {
		if _, err = tx.Exec("DELETE FROM files WHERE id=? AND project_id=?", id, p.ID); err != nil {
			return out, err
		}
		out.Deleted++
	}
	for _, s := range metadata {
		if _, err = tx.Exec("UPDATE files SET mtime_ns=?,size=? WHERE project_id=? AND path=?", s.Mtime, s.Size, p.ID, s.Path); err != nil {
			return out, err
		}
	}
	for _, s := range changed {
		if err = writeSource(tx, p.ID, s); err != nil {
			return out, err
		}
	}
	// Enqueue migrated and offline-indexed files that have no worker result yet.
	if _, err = tx.Exec("INSERT OR IGNORE INTO analysis_jobs(file_id,digest,language,state,updated_at) SELECT id,digest,language,'queued',? FROM files WHERE project_id=?", now, p.ID); err != nil {
		return out, err
	}
	return out, tx.Commit()
}

// Process a bounded batch supplied by the service supervisor.
func main() {
	database := flag.String("db", "", "central SQLite database")
	flag.Parse()
	if *database == "" {
		log.Fatal("--db is required")
	}
	db, err := sql.Open("sqlite", *database)
	if err != nil {
		log.Fatal(err)
	}
	defer db.Close()
	db.SetMaxOpenConns(1)
	for _, pragma := range []string{"PRAGMA busy_timeout=30000", "PRAGMA foreign_keys=ON"} {
		if _, err = db.Exec(pragma); err != nil {
			log.Fatal(err)
		}
	}
	var projects []project
	if err = json.NewDecoder(io.LimitReader(os.Stdin, 16*1024*1024)).Decode(&projects); err != nil {
		log.Fatal(err)
	}
	encoder := json.NewEncoder(os.Stdout)
	failed := false
	for _, p := range projects {
		out, err := catalog(db, p)
		if err != nil {
			failed = true
			log.Printf("catalog %s: %v", p.ID, err)
			continue
		}
		if err = encoder.Encode(out); err != nil {
			log.Fatal(err)
		}
	}
	if failed {
		os.Exit(1)
	}
}
