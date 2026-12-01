package main

import "testing"

// Verify compiled glob objects are reused until the exclusion configuration changes.
func TestPolicyCache(t *testing.T) {
	p := project{ID: "test-policy", Exclude: []string{"vendor/*"}}
	first, err := policyFor(p)
	if err != nil {
		t.Fatal(err)
	}
	second, err := policyFor(p)
	if err != nil || first[0] != second[0] {
		t.Fatal("unchanged policy was recompiled")
	}
	p.Exclude = []string{"generated/*"}
	third, err := policyFor(p)
	if err != nil || third[0] == first[0] || allowed("generated/file.py", third) {
		t.Fatal("changed policy was not recompiled")
	}
}
