package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestReadOBSWebsocketPassword(t *testing.T) {
	root := t.TempDir()
	path := filepath.Join(root, "password")
	for _, tc := range []struct {
		name string
		data string
		mode os.FileMode
		ok   bool
	}{
		{"private", "synthetic-password", 0600, true},
		{"newline", "synthetic-password\n", 0600, true},
		{"empty", "", 0600, false},
		{"multiple-lines", "one\ntwo", 0600, false},
		{"nul", "one\x00two", 0600, false},
		{"oversized", strings.Repeat("x", 4097), 0600, false},
		{"public", "synthetic-password", 0644, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if err := os.Remove(path); err != nil && !os.IsNotExist(err) {
				t.Fatal(err)
			}
			if err := os.WriteFile(path, []byte(tc.data), tc.mode); err != nil {
				t.Fatal(err)
			}
			got, err := readOBSWebsocketPassword(path)
			if tc.ok {
				if err != nil || got != "synthetic-password" {
					t.Fatal("valid private fixture rejected")
				}
			} else if err == nil || got != "" {
				t.Fatal("invalid credential fixture accepted")
			}
		})
	}
	if _, err := readOBSWebsocketPassword(root); err == nil {
		t.Fatal("directory accepted")
	}
	link := filepath.Join(root, "link")
	private := filepath.Join(root, "private")
	if err := os.WriteFile(private, []byte("synthetic-password"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(private, link); err != nil {
		t.Skip("symlink unavailable")
	}
	if _, err := readOBSWebsocketPassword(link); err == nil {
		t.Fatal("symlink accepted")
	}
}
