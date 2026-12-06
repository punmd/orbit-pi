package abp

import (
	"bufio"
	"io"
	"strings"
	"sync"
)

// RuleSet holds parsed domain blocklist and allowlist rules compatible with
// Adblock Plus (ABP) syntax (||domain^, @@||domain^) and hosts files.
type RuleSet struct {
	mu      sync.RWMutex
	blocked map[string]struct{}
	allowed map[string]struct{}
}

func NewRuleSet() *RuleSet {
	return &RuleSet{
		blocked: make(map[string]struct{}, 65536),
		allowed: make(map[string]struct{}, 1024),
	}
}

// ParseReader ingests ABP filter rules or hosts-format lines into the RuleSet.
func (r *RuleSet) ParseReader(reader io.Reader) (addedBlock int, addedAllow int) {
	scanner := bufio.NewScanner(reader)
	buf := make([]byte, 0, 64*1024)
	scanner.Buffer(buf, 1024*1024)

	r.mu.Lock()
	defer r.mu.Unlock()

	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" || strings.HasPrefix(line, "!") || strings.HasPrefix(line, "#") || strings.HasPrefix(line, "[") {
			continue
		}
		// Skip cosmetic / element hiding rules (handled by optional MV3 extension)
		if strings.Contains(line, "##") || strings.Contains(line, "#@#") || strings.Contains(line, "#?#") {
			continue
		}

		// Exception rule: @@||example.com^
		if strings.HasPrefix(line, "@@||") {
			if dom := extractABPDomain(line[4:]); dom != "" {
				r.allowed[dom] = struct{}{}
				addedAllow++
			}
			continue
		}

		// Standard ABP domain block rule: ||ads.example.com^
		if strings.HasPrefix(line, "||") {
			if dom := extractABPDomain(line[2:]); dom != "" {
				r.blocked[dom] = struct{}{}
				addedBlock++
			}
			continue
		}

		// Hosts file format: 0.0.0.0 ads.example.com or 127.0.0.1 ads.example.com
		if strings.HasPrefix(line, "0.0.0.0 ") || strings.HasPrefix(line, "127.0.0.1 ") {
			fields := strings.Fields(line)
			if len(fields) >= 2 {
				dom := normalizeDomain(fields[1])
				if isValidDomain(dom) && dom != "localhost" {
					r.blocked[dom] = struct{}{}
					addedBlock++
				}
			}
		}
	}
	return addedBlock, addedAllow
}

// IsBlocked checks if domain or any parent domain is blocked (unless explicitly allowed).
func (r *RuleSet) IsBlocked(domain string) bool {
	dom := normalizeDomain(domain)
	if dom == "" {
		return false
	}

	r.mu.RLock()
	defer r.mu.RUnlock()

	// Check allowlist first (exact or parent)
	if matchDomainOrParent(r.allowed, dom) {
		return false
	}
	return matchDomainOrParent(r.blocked, dom)
}

// AllowDomain adds a domain to the runtime allowlist (thread-safe).
func (r *RuleSet) AllowDomain(domain string) bool {
	dom := normalizeDomain(domain)
	if !isValidDomain(dom) {
		return false
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	r.allowed[dom] = struct{}{}
	return true
}

// Stats returns counts of blocked and allowed domains.
func (r *RuleSet) Stats() (blockedCount int, allowedCount int) {
	r.mu.RLock()
	defer r.mu.RUnlock()
	return len(r.blocked), len(r.allowed)
}

func matchDomainOrParent(set map[string]struct{}, dom string) bool {
	cur := dom
	for {
		if _, ok := set[cur]; ok {
			return true
		}
		idx := strings.IndexByte(cur, '.')
		if idx < 0 {
			return false
		}
		cur = cur[idx+1:]
	}
}

func extractABPDomain(raw string) string {
	// Reject URL path rules (DNS sinkhole only blocks whole domains)
	if idx := strings.IndexByte(raw, '$'); idx >= 0 {
		opts := raw[idx+1:]
		// Ignore rules that are purely third-party or element/script specific if they have paths
		_ = opts
		raw = raw[:idx]
	}
	if strings.Contains(raw, "/") || strings.Contains(raw, "*") {
		return ""
	}
	raw = strings.TrimSuffix(raw, "^")
	dom := normalizeDomain(raw)
	if !isValidDomain(dom) {
		return ""
	}
	return dom
}

func normalizeDomain(d string) string {
	d = strings.ToLower(strings.TrimSpace(d))
	d = strings.TrimSuffix(d, ".")
	return d
}

func isValidDomain(d string) bool {
	if len(d) < 3 || len(d) > 253 || !strings.Contains(d, ".") {
		return false
	}
	for i := 0; i < len(d); i++ {
		c := d[i]
		if !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '.') {
			return false
		}
	}
	return true
}
