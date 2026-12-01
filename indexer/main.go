// Run the catalog independently of the MCP runtime.
package main

import (
	"bufio"
	"database/sql"
	"encoding/json"
	"flag"
	"io"
	"log"
	_ "modernc.org/sqlite"
	"os"
)

type reply struct {
	OK      bool
	Results []result
}

// Process a catalog request and retain partial failure information for recovery.
func runCatalog(db *sql.DB, projects []project) reply {
	response := reply{OK: true, Results: []result{}}
	for _, p := range projects {
		out, err := catalog(db, p)
		if err != nil {
			response.OK = false
			log.Printf("catalog %s: %v", p.ID, err)
			continue
		}
		response.Results = append(response.Results, out)
	}
	return response
}

// Read newline-framed catalog requests without restarting the indexer.
func streamCatalog(db *sql.DB) {
	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 4096), 16*1024*1024)
	encoder := json.NewEncoder(os.Stdout)
	for scanner.Scan() {
		var projects []project
		if err := json.Unmarshal(scanner.Bytes(), &projects); err != nil {
			log.Printf("catalog request: %v", err)
			if err = encoder.Encode(reply{OK: false}); err != nil {
				log.Fatal(err)
			}
			continue
		}
		if err := encoder.Encode(runCatalog(db, projects)); err != nil {
			log.Fatal(err)
		}
	}
	if err := scanner.Err(); err != nil {
		log.Fatal(err)
	}
}

// Process a one-shot or persistent catalog session supplied by the supervisor.
func main() {
	database := flag.String("db", "", "central SQLite database")
	stream := flag.Bool("stream", false, "process newline-framed requests")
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
	if *stream {
		streamCatalog(db)
		return
	}
	var projects []project
	if err = json.NewDecoder(io.LimitReader(os.Stdin, 16*1024*1024)).Decode(&projects); err != nil {
		log.Fatal(err)
	}
	encoder := json.NewEncoder(os.Stdout)
	response := runCatalog(db, projects)
	for _, out := range response.Results {
		if err = encoder.Encode(out); err != nil {
			log.Fatal(err)
		}
	}
	if !response.OK {
		os.Exit(1)
	}
}
