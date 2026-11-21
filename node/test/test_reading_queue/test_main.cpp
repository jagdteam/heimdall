// Host-side tests for ReadingQueue over a fake flash store (run with: pio test -e native).
#include <stdint.h>
#include <string.h>
#include <unity.h>

#include <string>
#include <vector>

#include "jws.h"
#include "reading_body.h"
#include "reading_queue.h"
#include "slot_store.h"

void setUp() {}
void tearDown() {}

// An in-memory flash that keeps flash's rules: a write can only clear bits, and an erase sets a sector to 0xFF.
// A write that would set a bit back to 1 is counted in violations() and refused.
class FakeSlotStore : public SlotStore {
 public:
  explicit FakeSlotStore(uint32_t sectors) : mem_(sectors * kSectorSize, 0xFF), sectors_(sectors), violations_(0) {}

  uint32_t slotCount() const override { return sectors_ * kSlotsPerSector; }

  bool read(uint32_t slot, uint8_t* buf) override {
    if (slot >= slotCount()) {
      return false;
    }
    memcpy(buf, &mem_[offset(slot)], kSlotSize);
    return true;
  }

  bool write(uint32_t slot, const uint8_t* buf) override {
    if (slot >= slotCount()) {
      return false;
    }
    uint8_t* p = &mem_[offset(slot)];
    for (size_t i = 0; i < kSlotSize; i++) {
      if (buf[i] & ~p[i]) {
        violations_++;
        return false;
      }
    }
    for (size_t i = 0; i < kSlotSize; i++) {
      p[i] &= buf[i];
    }
    return true;
  }

  bool markSent(uint32_t slot) override {
    if (slot >= slotCount()) {
      return false;
    }
    mem_[offset(slot)] &= kStateSent;
    return true;
  }

  bool eraseSector(uint32_t sector) override {
    if (sector >= sectors_) {
      return false;
    }
    memset(&mem_[sector * kSectorSize], 0xFF, kSectorSize);
    return true;
  }

  // Test helper: flips every bit of one byte inside a slot, as a torn write would leave it.
  void corrupt(uint32_t slot, size_t byteInSlot) { mem_[offset(slot) + byteInSlot] ^= 0x5A; }
  int violations() const { return violations_; }

 private:
  size_t offset(uint32_t slot) const { return (slot / kSlotsPerSector) * kSectorSize + (slot % kSlotsPerSector) * kSlotSize; }
  std::vector<uint8_t> mem_;
  uint32_t sectors_;
  int violations_;
};

static const uint8_t kSig[64] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10};

// Packs and pushes reading (boot, seq); returns the body text.
static std::string pushReading(ReadingQueue& q, uint32_t boot, uint32_t seq, DropReport* dropped = nullptr) {
  ReadingFields f{"node-01", boot, seq, 1794212345678ULL, 9015000ULL, 1009.842, 21.63, 0.2, true, false};
  char body[kReadingBodyMax];
  size_t n = packReadingBody(f, body, sizeof(body));
  TEST_ASSERT_TRUE(n > 0);
  TEST_ASSERT_TRUE(q.push(body, n, kSig, dropped) == PushResult::kOk);
  return std::string(body, n);
}

// The JWS of a body with kSig, built straight from the jws lib.
static std::string jwsOf(const std::string& body) {
  char input[kJwsMax];
  char msg[kJwsMax];
  size_t inLen = jwsSigningInput(body.c_str(), body.size(), input, sizeof(input));
  size_t n = jwsCompact(input, inLen, kSig, msg, sizeof(msg));
  return std::string(msg, n);
}

// Takes the oldest reading and returns its text; sets *idx.
static std::string peekText(ReadingQueue& q, uint32_t* idx) {
  char msg[kJwsMax];
  size_t n = 0;
  TEST_ASSERT_TRUE(q.peek(msg, sizeof(msg), &n, idx));
  return std::string(msg, n);
}

// Three pushed readings come out oldest first.
void test_order_kept() {
  FakeSlotStore store(3);
  ReadingQueue q(store);
  q.recover();
  std::string b0 = pushReading(q, 1, 0);
  std::string b1 = pushReading(q, 1, 1);
  std::string b2 = pushReading(q, 1, 2);
  TEST_ASSERT_EQUAL_UINT32(3, q.size());
  uint32_t idx = 0;
  TEST_ASSERT_EQUAL_STRING(jwsOf(b0).c_str(), peekText(q, &idx).c_str());
  TEST_ASSERT_TRUE(q.markSent(idx));
  TEST_ASSERT_EQUAL_STRING(jwsOf(b1).c_str(), peekText(q, &idx).c_str());
  TEST_ASSERT_TRUE(q.markSent(idx));
  TEST_ASSERT_EQUAL_STRING(jwsOf(b2).c_str(), peekText(q, &idx).c_str());
  TEST_ASSERT_TRUE(q.markSent(idx));
  TEST_ASSERT_EQUAL_UINT32(0, q.size());
  char msg[kJwsMax];
  size_t n;
  TEST_ASSERT_FALSE(q.peek(msg, sizeof(msg), &n, &idx));
  TEST_ASSERT_EQUAL_INT(0, store.violations());
}

// A reading stays until markSent: peek gives the same one again.
void test_delete_after_puback_only() {
  FakeSlotStore store(3);
  ReadingQueue q(store);
  q.recover();
  std::string b0 = pushReading(q, 1, 0);
  pushReading(q, 1, 1);
  uint32_t i1 = 0;
  uint32_t i2 = 0;
  std::string first = peekText(q, &i1);
  std::string again = peekText(q, &i2);
  TEST_ASSERT_EQUAL_STRING(first.c_str(), again.c_str());
  TEST_ASSERT_EQUAL_UINT32(i1, i2);
  TEST_ASSERT_EQUAL_UINT32(2, q.size());
  TEST_ASSERT_EQUAL_STRING(jwsOf(b0).c_str(), first.c_str());
  // a wrong write index changes nothing
  TEST_ASSERT_FALSE(q.markSent(i1 + 1));
  TEST_ASSERT_EQUAL_UINT32(2, q.size());
  TEST_ASSERT_TRUE(q.markSent(i1));
  TEST_ASSERT_EQUAL_UINT32(1, q.size());
}

// A new queue over the same flash finds the same readings; old boots come before new ones.
void test_survives_reboot() {
  FakeSlotStore store(3);
  std::string b1;
  std::string b2;
  {
    ReadingQueue q(store);
    q.recover();
    pushReading(q, 1, 0);
    b1 = pushReading(q, 1, 1);
    b2 = pushReading(q, 1, 2);
    uint32_t idx = 0;
    peekText(q, &idx);
    TEST_ASSERT_TRUE(q.markSent(idx));  // seq 0 was acked before the reboot
  }
  ReadingQueue q2(store);
  q2.recover();
  TEST_ASSERT_EQUAL_UINT32(2, q2.size());
  TEST_ASSERT_EQUAL_UINT32(0, q2.damagedAtRecover());
  std::string b3 = pushReading(q2, 2, 0);  // first reading of the next boot
  uint32_t idx = 0;
  TEST_ASSERT_EQUAL_STRING(jwsOf(b1).c_str(), peekText(q2, &idx).c_str());
  TEST_ASSERT_TRUE(q2.markSent(idx));
  TEST_ASSERT_EQUAL_STRING(jwsOf(b2).c_str(), peekText(q2, &idx).c_str());
  TEST_ASSERT_TRUE(q2.markSent(idx));
  TEST_ASSERT_EQUAL_STRING(jwsOf(b3).c_str(), peekText(q2, &idx).c_str());
  TEST_ASSERT_EQUAL_INT(0, store.violations());
}

// A full buffer erases the oldest sector, drops its unsent readings, and says how many and which.
void test_full_buffer_drops_oldest_sector() {
  FakeSlotStore store(3);  // 36 slots
  ReadingQueue q(store);
  q.recover();
  for (uint32_t s = 0; s < 36; s++) {
    DropReport d;
    pushReading(q, 1, s, &d);
    TEST_ASSERT_EQUAL_UINT32(0, d.count);
  }
  TEST_ASSERT_EQUAL_UINT32(36, q.size());
  DropReport d;
  std::string b36 = pushReading(q, 1, 36, &d);
  TEST_ASSERT_EQUAL_UINT32(kSlotsPerSector, d.count);
  TEST_ASSERT_EQUAL_UINT32(1, d.firstBoot);
  TEST_ASSERT_EQUAL_UINT32(0, d.firstSeq);
  TEST_ASSERT_EQUAL_UINT32(1, d.lastBoot);
  TEST_ASSERT_EQUAL_UINT32(11, d.lastSeq);
  TEST_ASSERT_EQUAL_UINT32(kSlotsPerSector, q.droppedTotal());
  TEST_ASSERT_EQUAL_UINT32(36 - kSlotsPerSector + 1, q.size());
  // the oldest left is seq 12
  uint32_t idx = 0;
  char want[kReadingBodyMax];
  ReadingFields f{"node-01", 1, 12, 1794212345678ULL, 9015000ULL, 1009.842, 21.63, 0.2, true, false};
  size_t n = packReadingBody(f, want, sizeof(want));
  TEST_ASSERT_EQUAL_STRING(jwsOf(std::string(want, n)).c_str(), peekText(q, &idx).c_str());
  (void)b36;
  TEST_ASSERT_EQUAL_INT(0, store.violations());
}

// A slot with a bad CRC is skipped at recover and counted.
void test_torn_write_skipped_and_counted() {
  FakeSlotStore store(3);
  {
    ReadingQueue q(store);
    q.recover();
    pushReading(q, 1, 0);
    pushReading(q, 1, 1);
    pushReading(q, 1, 2);
  }
  store.corrupt(1, kSlotBodyOffset + 3);  // the middle reading
  ReadingQueue q2(store);
  q2.recover();
  TEST_ASSERT_EQUAL_UINT32(1, q2.damagedAtRecover());
  TEST_ASSERT_EQUAL_UINT32(2, q2.size());
  uint32_t idx = 0;
  peekText(q2, &idx);
  TEST_ASSERT_TRUE(q2.markSent(idx));
  char msg[kJwsMax];
  size_t n = 0;
  TEST_ASSERT_TRUE(q2.peek(msg, sizeof(msg), &n, &idx));  // skips the damaged slot, finds seq 2
  TEST_ASSERT_TRUE(q2.markSent(idx));
  TEST_ASSERT_EQUAL_UINT32(0, q2.size());
}

// The rebuilt message equals jwsCompact(jwsSigningInput(body), sig) byte for byte.
void test_rebuilt_jws_matches() {
  FakeSlotStore store(3);
  ReadingQueue q(store);
  q.recover();
  std::string body = pushReading(q, 3, 51204);
  uint32_t idx = 0;
  std::string got = peekText(q, &idx);
  std::string want = jwsOf(body);
  TEST_ASSERT_EQUAL_UINT32(want.size(), got.size());
  TEST_ASSERT_EQUAL_MEMORY(want.data(), got.data(), want.size());
}

// The longest body packReadingBody can make is 219 bytes; it fits a slot and comes back intact.
void test_longest_body_fits() {
  ReadingFields f{"abcdefghijklmnopqrstuvwxyz012345", 4294967295u, 4294967295u, UINT64_MAX, UINT64_MAX,
                  1100.0,                            -40.0,        -180.0,      false,      false};
  char body[kReadingBodyMax];
  size_t n = packReadingBody(f, body, sizeof(body));
  TEST_ASSERT_EQUAL_UINT32(219, n);
  TEST_ASSERT_TRUE(n <= kSlotBodyMax);
  FakeSlotStore store(3);
  ReadingQueue q(store);
  q.recover();
  TEST_ASSERT_TRUE(q.push(body, n, kSig) == PushResult::kOk);
  uint32_t idx = 0;
  std::string got = peekText(q, &idx);
  TEST_ASSERT_EQUAL_STRING(jwsOf(std::string(body, n)).c_str(), got.c_str());
  // and it survives a reboot
  ReadingQueue q2(store);
  q2.recover();
  TEST_ASSERT_EQUAL_UINT32(1, q2.size());
}

// A body longer than the slot holds is refused and nothing is stored.
void test_too_long_body_refused() {
  FakeSlotStore store(3);
  ReadingQueue q(store);
  q.recover();
  char body[kSlotBodyMax + 1];
  memset(body, 'a', sizeof(body));
  TEST_ASSERT_TRUE(q.push(body, sizeof(body), kSig) == PushResult::kBodyTooLong);
  TEST_ASSERT_EQUAL_UINT32(0, q.size());
}

// The slot geometry: 12 slots of 341 bytes fit a 4 KB sector.
void test_geometry() {
  TEST_ASSERT_TRUE(kSlotsPerSector * kSlotSize <= kSectorSize);
  TEST_ASSERT_EQUAL_UINT32(73, kSlotBodyOffset);
  TEST_ASSERT_EQUAL_UINT32(268, kSlotBodyMax);
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_order_kept);
  RUN_TEST(test_delete_after_puback_only);
  RUN_TEST(test_survives_reboot);
  RUN_TEST(test_full_buffer_drops_oldest_sector);
  RUN_TEST(test_torn_write_skipped_and_counted);
  RUN_TEST(test_rebuilt_jws_matches);
  RUN_TEST(test_longest_body_fits);
  RUN_TEST(test_too_long_body_refused);
  RUN_TEST(test_geometry);
  return UNITY_END();
}
