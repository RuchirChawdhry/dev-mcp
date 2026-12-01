// Discover and read permitted Git source files.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"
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

