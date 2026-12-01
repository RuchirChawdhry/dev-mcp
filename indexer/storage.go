// Persist content and analysis jobs transactionally.
package main

import (
	"database/sql"
	"strings"
	"time"
)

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

