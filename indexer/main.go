// Run the catalog independently of the MCP runtime.
package main

import (
	"database/sql"
	"encoding/json"
	"flag"
	"io"
	"log"
	_ "modernc.org/sqlite"
	"os"
)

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
