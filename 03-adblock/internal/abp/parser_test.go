package abp

import (
	"strings"
	"testing"
)

func TestRuleSetABPAndHosts(t *testing.T) {
	sample := `
! Title: Sample OrbitPi List
[Adblock Plus 2.0]
||doubleclick.net^
||ads.thai-example.co.th^$third-party
||page.example.com/banner.js^
example.com##.ad-banner
@@||safe.doubleclick.net^
0.0.0.0 tracker.example.org
127.0.0.1 localhost
`
	rs := NewRuleSet()
	blk, alw := rs.ParseReader(strings.NewReader(sample))
	if blk != 3 {
		t.Fatalf("expected 3 blocked domains, got %d", blk)
	}
	if alw != 1 {
		t.Fatalf("expected 1 allowed domain, got %d", alw)
	}

	if !rs.IsBlocked("sub.doubleclick.net") {
		t.Errorf("expected sub.doubleclick.net to be blocked")
	}
	if rs.IsBlocked("safe.doubleclick.net") {
		t.Errorf("expected safe.doubleclick.net to be allowed by exception rule")
	}
	if !rs.IsBlocked("ads.thai-example.co.th.") {
		t.Errorf("expected ads.thai-example.co.th to be blocked")
	}
	if !rs.IsBlocked("tracker.example.org") {
		t.Errorf("expected tracker.example.org to be blocked")
	}
	if rs.IsBlocked("google.com") {
		t.Errorf("expected google.com not to be blocked")
	}

	if !rs.AllowDomain("ads.thai-example.co.th") {
		t.Fatalf("expected AllowDomain to accept valid domain")
	}
	if rs.IsBlocked("ads.thai-example.co.th") {
		t.Errorf("expected ads.thai-example.co.th to be allowed after AllowDomain")
	}
}
