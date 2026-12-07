package dns

import (
	"encoding/binary"
	"errors"
	"log"
	"net"
	"strings"
	"sync/atomic"
	"time"

	"orbitpi/adblock/internal/abp"
)

const (
	typeA    = 1
	typeAAAA = 28
)

type Server struct {
	ListenAddr string
	Upstream   string
	Rules      atomic.Pointer[abp.RuleSet]
	Enabled    atomic.Bool

	TotalQueries   atomic.Uint64
	BlockedQueries atomic.Uint64
}

func NewServer(listenAddr, upstream string, rules *abp.RuleSet) *Server {
	s := &Server{
		ListenAddr: listenAddr,
		Upstream:   upstream,
	}
	s.Rules.Store(rules)
	s.Enabled.Store(true)
	return s
}

func (s *Server) SetRules(rules *abp.RuleSet) {
	s.Rules.Store(rules)
}

func (s *Server) Start() error {
	addr, err := net.ResolveUDPAddr("udp", s.ListenAddr)
	if err != nil {
		return err
	}
	conn, err := net.ListenUDP("udp", addr)
	if err != nil {
		return err
	}
	defer conn.Close()

	log.Printf("[DNS] Sinkhole listening on %s (upstream %s)", s.ListenAddr, s.Upstream)
	buf := make([]byte, 4096)
	for {
		n, clientAddr, err := conn.ReadFromUDP(buf)
		if err != nil {
			continue
		}
		packet := make([]byte, n)
		copy(packet, buf[:n])
		go s.handlePacket(conn, clientAddr, packet)
	}
}

func (s *Server) handlePacket(conn *net.UDPConn, clientAddr *net.UDPAddr, req []byte) {
	s.TotalQueries.Add(1)
	domain, qtype, qEnd, err := parseQuestion(req)
	if s.Enabled.Load() && err == nil && s.Rules.Load().IsBlocked(domain) {
		s.BlockedQueries.Add(1)
		resp := buildSinkholeResponse(req, qtype, qEnd)
		_, _ = conn.WriteToUDP(resp, clientAddr)
		return
	}

	resp, err := forwardUDP(s.Upstream, req)
	if err != nil {
		return
	}
	_, _ = conn.WriteToUDP(resp, clientAddr)
}

func parseQuestion(pkt []byte) (string, uint16, int, error) {
	if len(pkt) < 12 {
		return "", 0, 0, errors.New("short dns header")
	}
	qdCount := binary.BigEndian.Uint16(pkt[4:6])
	if qdCount == 0 {
		return "", 0, 0, errors.New("no question")
	}
	idx := 12
	var labels []string
	for idx < len(pkt) {
		length := int(pkt[idx])
		idx++
		if length == 0 {
			break
		}
		if length&0xC0 != 0 || idx+length > len(pkt) {
			return "", 0, 0, errors.New("invalid label")
		}
		labels = append(labels, string(pkt[idx:idx+length]))
		idx += length
	}
	if idx+4 > len(pkt) {
		return "", 0, 0, errors.New("truncated question")
	}
	qtype := binary.BigEndian.Uint16(pkt[idx : idx+2])
	return strings.Join(labels, "."), qtype, idx + 4, nil
}

func buildSinkholeResponse(req []byte, qtype uint16, qEnd int) []byte {
	resp := make([]byte, qEnd)
	copy(resp, req[:qEnd])

	// Flags: QR=1, AA=1, RD=copied, RA=1, RCODE=0 (NOERROR)
	flags := uint16(0x8480)
	if req[2]&0x01 != 0 {
		flags |= 0x0100
	}
	binary.BigEndian.PutUint16(resp[2:4], flags)
	binary.BigEndian.PutUint16(resp[4:6], 1) // QDCOUNT=1
	binary.BigEndian.PutUint16(resp[8:10], 0)
	binary.BigEndian.PutUint16(resp[10:12], 0)

	if qtype == typeA {
		binary.BigEndian.PutUint16(resp[6:8], 1) // ANCOUNT=1
		// Pointer to name at offset 12 (0xC00C), Type A, Class IN, TTL 60s, RDLENGTH 4, 0.0.0.0
		answer := []byte{
			0xC0, 0x0C,
			0x00, 0x01,
			0x00, 0x01,
			0x00, 0x00, 0x00, 0x3C,
			0x00, 0x04,
			0x00, 0x00, 0x00, 0x00,
		}
		return append(resp, answer...)
	}

	if qtype == typeAAAA {
		binary.BigEndian.PutUint16(resp[6:8], 1) // ANCOUNT=1
		answer := []byte{
			0xC0, 0x0C,
			0x00, 0x1C,
			0x00, 0x01,
			0x00, 0x00, 0x00, 0x3C,
			0x00, 0x10,
			0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
		}
		return append(resp, answer...)
	}

	// For other record types, return empty NOERROR response
	binary.BigEndian.PutUint16(resp[6:8], 0)
	return resp
}

func forwardUDP(upstream string, req []byte) ([]byte, error) {
	conn, err := net.DialTimeout("udp", upstream, 3*time.Second)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(3 * time.Second))
	if _, err := conn.Write(req); err != nil {
		return nil, err
	}
	buf := make([]byte, 4096)
	n, err := conn.Read(buf)
	if err != nil {
		return nil, err
	}
	return buf[:n], nil
}
