package main

import (
	"errors"
	"io"
	"os"
	"strings"
)

// The parent directory must be controlled by the operator or systemd.
// Accept only a readable
// private regular file; never report the path or its contents to logs.
func readOBSWebsocketPassword(path string) (string, error) {
	rejected := errors.New("invalid OBS password file")
	before, err := os.Lstat(path)
	if err != nil || !before.Mode().IsRegular() || before.Mode().Perm()&0077 != 0 || before.Size() > 4096 {
		return "", rejected
	}
	file, err := os.Open(path)
	if err != nil {
		return "", rejected
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !os.SameFile(before, info) || !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 {
		return "", rejected
	}
	data, err := io.ReadAll(io.LimitReader(file, 4097))
	if err != nil || len(data) > 4096 {
		return "", rejected
	}
	password := strings.TrimSuffix(string(data), "\n")
	if password == "" || strings.ContainsAny(password, "\r\n\x00") {
		return "", rejected
	}
	return password, nil
}
