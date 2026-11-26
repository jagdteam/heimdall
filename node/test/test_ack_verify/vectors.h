// Ack test vectors, each message as its three parts like docs/data-schema.md prints them (a whole compact message
// reads as a login token to secret scanners). Do not retype.
#ifndef ACK_VECTORS_H
#define ACK_VECTORS_H

// From docs/data-schema.md "Test vector": the example server key as raw X || Y, and its signed example ack.
static const char kSchemaServerXyHex[] = "e0ee75492b54061bebf8fc090cc2660d5d3210cd5ceff4ff1b8ff0f6387a77891a4f3ae4831df14aa438f54da8d352f485b556722d86ab18e50427bdd36886b6";
static const char* const kSchemaAck[3] = {
    "eyJhbGciOiJFUzI1NiJ9",
    "eyJ2IjoxLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInN0YXRlIjoib2sifQ",
    "EkiJSiIIuvJjkneexUCaHATjnLH2OgIal0Glktg9XL3spkVc2J1YJJxLvfq8OP9UQ4VBHR19S5RyQBf1N3BvRQ"};

// Signed on 2026-11-16 with a throwaway P-256 key made for these tests and discarded; only its public half is
// kept. Each body is in its comment.
static const char kThrowawayXyHex[] = "149a7401bd0959d2988295105f5ae6307d6bfad71ae271ca4b8419d7ce3ece32668191ff5563e54236d19a44ba8a489c499170600deb31a141a291312d1220ff";

// {"v":1,"node":"node-01","boot":3,"seq":51204,"state":"ok"}
static const char* const kOkAck[3] = {
    "eyJhbGciOiJFUzI1NiJ9",
    "eyJ2IjoxLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInN0YXRlIjoib2sifQ",
    "6cKbaeOpO0RhM7O9m9_gT0lz0p3pZI-17y9bWJD2DIsJZq5vXWl-T7r46PLCKjfJfoJ9VzDkkYh8R6ytqBaQOA"};

// {"v":1,"node":"node-01","boot":3,"seq":51204,"state":"stale"}
static const char* const kStaleAck[3] = {
    "eyJhbGciOiJFUzI1NiJ9",
    "eyJ2IjoxLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInN0YXRlIjoic3RhbGUifQ",
    "dZUhNQ--zhLX893eBUFXJT9WvJZ_R-_uc2ybXanvlmzVHFkhbL4UZFT_9gAkXmpSVq8pL4EUxUpc5bcCL7EqQQ"};

// {"v":1, "node":"node-01","boot":3,"seq":51204,"state":"ok"} (a space after the first comma)
static const char* const kSpacedAck[3] = {
    "eyJhbGciOiJFUzI1NiJ9",
    "eyJ2IjoxLCAibm9kZSI6Im5vZGUtMDEiLCJib290IjozLCJzZXEiOjUxMjA0LCJzdGF0ZSI6Im9rIn0",
    "dyW7Fde9fqmYG3XC0TNOi1Bj4baZT9kl09v8_ohp36y-O_EHkN_PVg9zM-Hq2rBuL1xcAri2xlKqKAih0gxBgQ"};

// {"v":2,"node":"node-01","boot":3,"seq":51204,"state":"ok"}
static const char* const kV2Ack[3] = {
    "eyJhbGciOiJFUzI1NiJ9",
    "eyJ2IjoyLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInN0YXRlIjoib2sifQ",
    "ho8j5q1Ms2NDM-YcilpRbZBa96oddNPwHFL_K2eUYjQDQA_oB0h6zLcTXnmFlN94aCFZ1diUIf2yVUT2sKwGSw"};

// {"v":1,"node":"node-01","boot":3,"seq":51204,"state":"ok","x":1}
static const char* const kExtraAck[3] = {
    "eyJhbGciOiJFUzI1NiJ9",
    "eyJ2IjoxLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInN0YXRlIjoib2siLCJ4IjoxfQ",
    "HonRPlLY9Nu-DAc_FPV949hQ1jnxXP318GZsPwiX7bEi-C_64RRkqAT1ndWiVM2z5s0przTnHGuwM6NNg-IVLw"};

#endif
