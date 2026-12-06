package main

import (
	"encoding/json"
	"log"
	"net/http"
	"os"
	"strings"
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

func loadAllRules(customPath string, urls []string) *abp.RuleSet {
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

	totalBlk, totalAlw := rs.Stats()
	log.Printf("[Rules] Active RuleSet ready: %d blocked domains, %d exceptions", totalBlk, totalAlw)
	return rs
}

func main() {
	dnsAddr := getEnv("DNS_LISTEN_ADDR", ":53")
	httpAddr := getEnv("HTTP_ADMIN_ADDR", ":8053")
	upstream := getEnv("UPSTREAM_DNS", "1.1.1.1:53")
	customPath := getEnv("CUSTOM_RULES_PATH", "/etc/orbit-adblock/custom-rules.txt")
	listURLs := strings.Split(getEnv("FILTER_LIST_URLS",
		"https://easylist.to/easylist/easylist.txt,https://raw.githubusercontent.com/nice-thai/thai-adblock-list/master/thai-adblock-list.txt"), ",")

	rules := loadAllRules(customPath, listURLs)
	srv := dns.NewServer(dnsAddr, upstream, rules)

	// Background daily refresh in RAM
	go func() {
		ticker := time.NewTicker(24 * time.Hour)
		defer ticker.Stop()
		for range ticker.C {
			srv.SetRules(loadAllRules(customPath, listURLs))
		}
	}()

	// Lightweight HTTP Status & Reload API
	mux := http.NewServeMux()
	mux.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`{"status":"ok"}`))
	})
	mux.HandleFunc("/stats", func(w http.ResponseWriter, r *http.Request) {
		blk, alw := srv.Rules.Load().Stats()
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"blocked_domains": blk,
			"allowed_domains": alw,
			"total_queries":   srv.TotalQueries.Load(),
			"blocked_queries": srv.BlockedQueries.Load(),
		})
	})
	mux.HandleFunc("/reload", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			w.WriteHeader(http.StatusMethodNotAllowed)
			return
		}
		srv.SetRules(loadAllRules(customPath, listURLs))
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"reloaded":true}`))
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
