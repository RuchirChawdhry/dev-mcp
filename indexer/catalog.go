// Reconcile Git inventory and apply path-specific notifications in bounded batches.
package main

import (
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"
)

type candidate struct {
	name, path, lang string
	info             os.FileInfo
	prior            signature
	exists           bool
}

type prepared struct {
	item candidate
	data source
	err  error
}

// Read sources in parallel before acquiring SQLite's writer lock.
func prepare(items []candidate) []prepared {
	out := make([]prepared, len(items))
	var wg sync.WaitGroup
	workers := min(4, len(items))
	for worker := 0; worker < workers; worker++ {
		wg.Add(1)
		go func(start int) {
			defer wg.Done()
			for i := start; i < len(items); i += workers {
				item := items[i]
				data, err := readSource(item.path, item.name, item.lang, item.info)
				out[i] = prepared{item, data, err}
			}
		}(worker)
	}
	wg.Wait()
	return out
}

// Publish one durable batch; later reconciliations skip committed signatures.
func commitBatch(db *sql.DB, p project, out *result, items []candidate, remove []int64) error {
	rows := prepare(items)
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	for _, id := range remove {
		if _, err = tx.Exec("DELETE FROM files WHERE id=? AND project_id=?", id, p.ID); err != nil {
			return err
		}
		out.Deleted++
	}
	for _, row := range rows {
		item, s := row.item, row.data
		if row.err != nil {
			out.Skipped++
			if item.exists {
				if _, err = tx.Exec("DELETE FROM files WHERE id=? AND project_id=?", item.prior.ID, p.ID); err != nil {
					return err
				}
				out.Deleted++
			}
			continue
		}
		if item.exists && item.prior.Digest == s.Digest && !p.Force {
			if _, err = tx.Exec("UPDATE files SET mtime_ns=?,size=? WHERE id=?", s.Mtime, s.Size, item.prior.ID); err != nil {
				return err
			}
			out.Unchanged++
			continue
		}
		if err = writeSource(tx, p.ID, s); err != nil {
			return err
		}
		if item.exists {
			out.Updated++
		} else {
			out.Added++
		}
	}
	return tx.Commit()
}

type compiledPolicy struct {
	globs    []string
	patterns []*regexp.Regexp
}

var policies = map[string]compiledPolicy{}

// Compile a project's exclusions only when its configuration changes.
func policyFor(p project) ([]*regexp.Regexp, error) {
	if cached, ok := policies[p.ID]; ok && slices.Equal(cached.globs, p.Exclude) {
		return cached.patterns, nil
	}
	patterns := []*regexp.Regexp{}
	for _, e := range p.Exclude {
		if strings.Contains(e, "[") {
			return nil, fmt.Errorf("character-class exclusions require migration to * or ?; refusing to index")
		}
		patterns = append(patterns, pattern(e))
	}
	if len(policies) >= 4096 {
		clear(policies)
	}
	policies[p.ID] = compiledPolicy{slices.Clone(p.Exclude), patterns}
	return patterns, nil
}

// Reconcile a project, or update only the paths supplied by the native watcher.
func catalog(db *sql.DB, p project) (result, error) {
	out := result{Project: p.ID, Complete: true}
	patterns, err := policyFor(p)
	if err != nil {
		return out, err
	}
	var priorComplete bool
	if p.Paths != nil {
		if err := db.QueryRow("SELECT complete FROM indexed_projects WHERE project_id=?", p.ID).Scan(&priorComplete); err != nil || !priorComplete {
			p.Paths = nil
		}
	}
	old, err := previousPaths(db, p.ID, p.Paths)
	if err != nil {
		return out, err
	}
	ignored := map[string]bool{}
	if p.Paths != nil {
		var added []string
		for _, name := range p.Paths {
			if _, exists := old[name]; !exists && allowed(name, patterns) {
				added = append(added, name)
			}
		}
		ignored, err = ignoredPaths(p.Root, added)
		if err != nil {
			p.Paths = nil
			old, err = previousPaths(db, p.ID, nil)
			if err != nil {
				return out, err
			}
			ignored = map[string]bool{}
		}
	}
	now := float64(time.Now().UnixMilli()) / 1000
	if _, err = db.Exec("INSERT INTO indexed_projects VALUES(?,?,?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET root=excluded.root,indexed_at=excluded.indexed_at,complete=0,warnings=excluded.warnings", p.ID, p.Root, now, false, 0, "[\"Catalog in progress\"]"); err != nil {
		return out, err
	}
	seen := map[string]bool{}
	items := []candidate{}
	remove := []int64{}
	var size int64
	// Commit a bounded batch before accepting additional source content.
	flush := func() error {
		if len(items) == 0 && len(remove) == 0 {
			return nil
		}
		e := commitBatch(db, p, &out, items, remove)
		items, remove, size = nil, nil, 0
		return e
	}
	// Collect one path using its already-read filesystem metadata.
	visit := func(name string) error {
		if seen[name] {
			return nil
		}
		seen[name] = true
		prior, exists := old[name]
		delete(old, name)
		if !allowed(name, patterns) || ignored[name] {
			if exists {
				remove = append(remove, prior.ID)
			}
		} else {
			path, info, e := safeFile(p.Root, name)
			if e != nil {
				out.Skipped++
				if exists {
					remove = append(remove, prior.ID)
				}
			} else if exists && !p.Force && p.Paths == nil && prior.Size == info.Size() && prior.Mtime == info.ModTime().UnixNano() {
				out.Unchanged++
			} else {
				lang := languages[strings.ToLower(filepath.Ext(name))]
				if filepath.Base(name) == "CMakeLists.txt" {
					lang = "cmake"
				}
				if lang == "" {
					lang = "text"
				}
				if size+info.Size() > maxBytes {
					if e = flush(); e != nil {
						return e
					}
				}
				items = append(items, candidate{name, path, lang, info, prior, exists})
				size += info.Size()
			}
		}
		if len(items)+len(remove) >= maxFiles {
			return flush()
		}
		return nil
	}
	if p.Paths == nil {
		err = gitFiles(p.Root, visit)
	} else {
		for _, name := range p.Paths {
			if err = visit(name); err != nil {
				break
			}
		}
	}
	if err != nil {
		out.Complete = false
		return out, err
	}
	if p.Paths == nil {
		for _, sig := range old {
			remove = append(remove, sig.ID)
			if len(items)+len(remove) >= maxFiles {
				if err = flush(); err != nil {
					return out, err
				}
			}
		}
	}
	if err = flush(); err != nil {
		return out, err
	}
	if _, err = db.Exec("INSERT OR IGNORE INTO analysis_jobs(file_id,digest,language,state,updated_at) SELECT id,digest,language,'queued',? FROM files WHERE project_id=?", now, p.ID); err != nil {
		return out, err
	}
	_, err = db.Exec("UPDATE indexed_projects SET indexed_at=?,complete=1,skipped=?,warnings='[]' WHERE project_id=?", now, out.Skipped, p.ID)
	return out, err
}
