// Reconcile existing catalog records with Git inventory.
package main

import (
	"database/sql"
	"fmt"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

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

