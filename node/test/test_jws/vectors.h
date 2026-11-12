// Generated from docs/data-schema.md "Test vector" and "Reading" by a script; do not retype.
#ifndef VECTORS_H
#define VECTORS_H

static const char kReadingBody[] = R"V({"v":1,"node":"node-01","boot":3,"seq":51204,"ts":1794212345678,"up_ms":9015000,"p_hpa":1009.842,"temp_c":21.63,"tilt_deg":0.2,"armed":true,"tamper":false})V";
static const char kReadingHeader[] = R"V(eyJhbGciOiJFUzI1NiJ9)V";
static const char kReadingBodyB64[] = R"V(eyJ2IjoxLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInRzIjoxNzk0MjEyMzQ1Njc4LCJ1cF9tcyI6OTAxNTAwMCwicF9ocGEiOjEwMDkuODQyLCJ0ZW1wX2MiOjIxLjYzLCJ0aWx0X2RlZyI6MC4yLCJhcm1lZCI6dHJ1ZSwidGFtcGVyIjpmYWxzZX0)V";
static const char kReadingSig[] = R"V(79JZIcLpTQR-cMv1iXUeVfQDEGKlNfoQWRvPJ54WUW_OWepNvoyNfQ2EKcshod4fhh4ihmtpaWsPHzcFV6UQnQ)V";
static const char kAckHeader[] = R"V(eyJhbGciOiJFUzI1NiJ9)V";
static const char kAckBodyB64[] = R"V(eyJ2IjoxLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInN0YXRlIjoib2sifQ)V";
static const char kAckSig[] = R"V(EkiJSiIIuvJjkneexUCaHATjnLH2OgIal0Glktg9XL3spkVc2J1YJJxLvfq8OP9UQ4VBHR19S5RyQBf1N3BvRQ)V";
static const char kNodeRawHex[] = R"V(505d6748f4cfa3c8093d8180a41d876555df96f02323a8ce499e3f77124a6731e432e0bb818c6095a2ff4b1a6bfec93ab7e34166fd4ad289da8f6ee0e1487c8b)V";
static const char kNodePem[] = R"V(-----BEGIN PUBLIC KEY-----
MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEUF1nSPTPo8gJPYGApB2HZVXflvAj
I6jOSZ4/dxJKZzHkMuC7gYxglaL/Sxpr/sk6t+NBZv1K0onaj27g4Uh8iw==
-----END PUBLIC KEY-----
)V";

#endif
