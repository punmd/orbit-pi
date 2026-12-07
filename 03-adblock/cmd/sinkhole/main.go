package main

import (
	"encoding/json"
	"log"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"

	"orbitpi/adblock/internal/abp"
	"orbitpi/adblock/internal/dns"
)

func getEnv(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func loadAllRules(customPath string, urls []string, runtimeAllowed []string) *abp.RuleSet {
	rs := abp.NewRuleSet()

	// 1. Load local custom rules first
	if f, err := os.Open(customPath); err == nil {
		blk, alw := rs.ParseReader(f)
		_ = f.Close()
		log.Printf("[Rules] Loaded local %s (block=%d, allow=%d)", customPath, blk, alw)
	}

	// 2. Fetch remote ABP / Hosts lists directly into RAM (zero SD-card writes)
	client := &http.Client{Timeout: 25 * time.Second}
	for _, u := range urls {
		u = strings.TrimSpace(u)
		if u == "" {
			continue
		}
		resp, err := client.Get(u)
		if err != nil {
			log.Printf("[Rules] Warn: failed to fetch %s: %v", u, err)
			continue
		}
		blk, alw := rs.ParseReader(resp.Body)
		_ = resp.Body.Close()
		log.Printf("[Rules] Fetched %s (block=%d, allow=%d)", u, blk, alw)
	}

	// 3. Re-apply runtime quick whitelists (e.g. added via Telegram Bot)
	for _, dom := range runtimeAllowed {
		rs.AllowDomain(dom)
	}

	totalBlk, totalAlw := rs.Stats()
	log.Printf("[Rules] Active RuleSet ready: %d blocked domains, %d exceptions", totalBlk, totalAlw)
	return rs
}

func checkAdminKey(r *http.Request, adminKey string) bool {
	if adminKey == "" {
		return true
	}
	return r.Header.Get("X-API-Key") == adminKey
}

func main() {
	dnsAddr := getEnv("DNS_LISTEN_ADDR", ":53")
	httpAddr := getEnv("HTTP_ADMIN_ADDR", ":8053")
	upstream := getEnv("UPSTREAM_DNS", "1.1.1.1:53")
	customPath := getEnv("CUSTOM_RULES_PATH", "/etc/orbit-adblock/custom-rules.txt")
	adminKey := getEnv("ADBLOCK_ADMIN_KEY", "")
	listURLs := strings.Split(getEnv("FILTER_LIST_URLS",
		"https://easylist.to/easylist/easylist.txt,https://raw.githubusercontent.com/nice-thai/thai-adblock-list/master/thai-adblock-list.txt"), ",")

	var wlMu sync.Mutex
	var runtimeWhitelist []string

	rules := loadAllRules(customPath, listURLs, runtimeWhitelist)
	srv := dns.NewServer(dnsAddr, upstream, rules)

	// Background daily refresh in RAM
	go func() {
		ticker := time.NewTicker(24 * time.Hour)
		defer ticker.Stop()
		for range ticker.C {
			wlMu.Lock()
			snapshot := append([]string(nil), runtimeWhitelist...)
			wlMu.Unlock()
			srv.SetRules(loadAllRules(customPath, listURLs, snapshot))
		}
	}()

	// Lightweight HTTP Status, Reload & Quick Whitelist API
	mux := http.NewServeMux()
	mux.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"status":"ok"}`))
	})
	mux.HandleFunc("/stats", func(w http.ResponseWriter, r *http.Request) {
		blk, alw := srv.Rules.Load().Stats()
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"enabled":         srv.Enabled.Load(),
			"blocked_domains": blk,
			"allowed_domains": alw,
			"total_queries":   srv.TotalQueries.Load(),
			"blocked_queries": srv.BlockedQueries.Load(),
		})
	})
	mux.HandleFunc("/toggle", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			w.WriteHeader(http.StatusMethodNotAllowed)
			return
		}
		if !checkAdminKey(r, adminKey) {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		var body struct {
			Enabled *bool `json:"enabled"`
		}
		_ = json.NewDecoder(r.Body).Decode(&body)
		next := !srv.Enabled.Load()
		if body.Enabled != nil {
			next = *body.Enabled
		}
		srv.Enabled.Store(next)
		log.Printf("[DNS] Blocking toggled -> enabled=%v", next)
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"enabled": next})
	})
	mux.HandleFunc("/reload", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			w.WriteHeader(http.StatusMethodNotAllowed)
			return
		}
		if !checkAdminKey(r, adminKey) {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		wlMu.Lock()
		snapshot := append([]string(nil), runtimeWhitelist...)
		wlMu.Unlock()
		srv.SetRules(loadAllRules(customPath, listURLs, snapshot))
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"reloaded":true}`))
	})
	mux.HandleFunc("/whitelist", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			w.WriteHeader(http.StatusMethodNotAllowed)
			return
		}
		if !checkAdminKey(r, adminKey) {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		var body struct {
			Domain string `json:"domain"`
		}
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			http.Error(w, `{"error":"invalid json"}`, http.StatusBadRequest)
			return
		}
		if !srv.Rules.Load().AllowDomain(body.Domain) {
			http.Error(w, `{"error":"invalid domain"}`, http.StatusBadRequest)
			return
		}
		wlMu.Lock()
		runtimeWhitelist = append(runtimeWhitelist, body.Domain)
		wlMu.Unlock()

		// Persist to custom-rules.txt if writable (best effort)
		if f, err := os.OpenFile(customPath, os.O_APPEND|os.O_WRONLY, 0644); err == nil {
			_, _ = f.WriteString("\n@@||" + strings.ToLower(strings.TrimSpace(body.Domain)) + "^\n")
			_ = f.Close()
		}

		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"whitelisted": strings.ToLower(strings.TrimSpace(body.Domain)),
		})
	})

	go func() {
		log.Printf("[HTTP] Admin API listening on %s", httpAddr)
		if err := http.ListenAndServe(httpAddr, mux); err != nil {
			log.Fatalf("[HTTP] Error: %v", err)
		}
	}()

	if err := srv.Start(); err != nil {
		log.Fatalf("[DNS] Fatal: %v", err)
	}
}
