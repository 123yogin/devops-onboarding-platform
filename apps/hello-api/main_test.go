package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func get(t *testing.T, path string) (int, string) {
	t.Helper()
	rec := httptest.NewRecorder()
	newMux().ServeHTTP(rec, httptest.NewRequest(http.MethodGet, path, nil))
	return rec.Code, rec.Body.String()
}

func TestRoot(t *testing.T) {
	t.Setenv("APP_GREETING", "hi")
	code, body := get(t, "/")
	if code != http.StatusOK || !strings.HasPrefix(body, "hi from hello-api") {
		t.Fatalf("got %d %q", code, body)
	}
}

func TestHealth(t *testing.T) {
	if code, body := get(t, "/healthz"); code != http.StatusOK || strings.TrimSpace(body) != "ok" {
		t.Fatalf("got %d %q", code, body)
	}
}

func TestMetricsCountsRequests(t *testing.T) {
	before := requests.Load()
	get(t, "/")
	if requests.Load() != before+1 {
		t.Fatal("counter did not increase")
	}
	if _, body := get(t, "/metrics"); !strings.Contains(body, "hello_requests_total") {
		t.Fatalf("metrics missing: %q", body)
	}
}

func TestUnknownPath(t *testing.T) {
	if code, _ := get(t, "/nope"); code != http.StatusNotFound {
		t.Fatalf("want 404, got %d", code)
	}
}
