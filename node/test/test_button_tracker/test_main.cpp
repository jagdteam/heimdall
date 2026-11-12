// Host-side tests for ButtonTracker (run with: pio test -e native).
#include <stdint.h>
#include <unity.h>

#include "button_tracker.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// Nothing pressed: nothing happens.
void test_idle_gives_no_event() {
  ButtonTracker button;
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(false, 0));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(false, 5000));
}

// A press held 100 ms then released is a short press, reported on release.
void test_short_press_fires_on_release() {
  ButtonTracker button;
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(true, 1000));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(true, 1030));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(false, 1130));
  TEST_ASSERT_EQUAL(ButtonEvent::ShortPress, button.update(false, 1160));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(false, 1200));
}

// A glitch shorter than the 30 ms debounce is ignored.
void test_bounce_is_ignored() {
  ButtonTracker button;
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(true, 1000));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(false, 1010));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(true, 1020));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(true, 1049));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(false, 1060));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(false, 1200));
}

// Holding 3000 ms fires LongHold once, and the release afterwards is silent.
void test_long_hold_fires_once() {
  ButtonTracker button;
  button.update(true, 1000);
  button.update(true, 1030);
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(true, 4029));
  TEST_ASSERT_EQUAL(ButtonEvent::LongHold, button.update(true, 4030));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(true, 6000));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(false, 6100));
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(false, 6130));
}

// After a long hold the next press works as a fresh press.
void test_press_after_long_hold_is_short_press() {
  ButtonTracker button;
  button.update(true, 0);
  button.update(true, 30);
  button.update(true, 3030);
  button.update(false, 3100);
  button.update(false, 3130);
  button.update(true, 4000);
  button.update(true, 4030);
  button.update(false, 4200);
  TEST_ASSERT_EQUAL(ButtonEvent::ShortPress, button.update(false, 4230));
}

// millis() wraps at 2^32; a press across the wrap still times correctly.
void test_short_press_across_millis_wrap() {
  ButtonTracker button;
  button.update(true, 0xFFFFFF00u);
  button.update(true, 0xFFFFFF20u);
  button.update(false, 0xFFFFFFF0u);
  TEST_ASSERT_EQUAL(ButtonEvent::ShortPress, button.update(false, 0x00000020u));
}

// A hold across the wrap still reaches 3000 ms.
void test_long_hold_across_millis_wrap() {
  ButtonTracker button;
  button.update(true, 0xFFFFFF00u);
  button.update(true, 0xFFFFFF20u);
  TEST_ASSERT_EQUAL(ButtonEvent::None, button.update(true, 2000));
  TEST_ASSERT_EQUAL(ButtonEvent::LongHold, button.update(true, 3000));
}

// isDown follows the debounced level: true once a press is stable, false once a release is stable.
void test_is_down_follows_the_debounced_level() {
  ButtonTracker button;
  TEST_ASSERT_FALSE(button.isDown());
  button.update(true, 1000);
  TEST_ASSERT_FALSE(button.isDown());  // still inside the debounce time
  button.update(true, 1030);
  TEST_ASSERT_TRUE(button.isDown());
  button.update(true, 2000);
  TEST_ASSERT_TRUE(button.isDown());
  button.update(false, 2100);
  TEST_ASSERT_TRUE(button.isDown());  // the release is not stable yet
  button.update(false, 2130);
  TEST_ASSERT_FALSE(button.isDown());
}

// isBusy is true from the first raw contact, before the debounce makes isDown true.
void test_is_busy_from_first_contact() {
  ButtonTracker button;
  button.update(false, 1000);
  TEST_ASSERT_FALSE(button.isBusy(1000));
  button.update(true, 1000);  // raw contact at t = 1000
  TEST_ASSERT_TRUE(button.isBusy(1001));
  TEST_ASSERT_FALSE(button.isDown());  // the debounced level has not caught up
}

// isBusy stays true through a bounce and turns false 30 ms after the release settles.
void test_is_busy_ends_30_ms_after_release_settles() {
  ButtonTracker button;
  button.update(true, 1000);
  button.update(true, 1040);   // stable press
  button.update(false, 1100);  // release
  button.update(true, 1105);   // bounce
  TEST_ASSERT_TRUE(button.isBusy(1106));
  button.update(false, 1110);  // release, settles from here
  TEST_ASSERT_TRUE(button.isBusy(1139));
  button.update(false, 1140);  // release is now stable
  TEST_ASSERT_FALSE(button.isDown());
  TEST_ASSERT_FALSE(button.isBusy(1140));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_idle_gives_no_event);
  RUN_TEST(test_short_press_fires_on_release);
  RUN_TEST(test_bounce_is_ignored);
  RUN_TEST(test_long_hold_fires_once);
  RUN_TEST(test_press_after_long_hold_is_short_press);
  RUN_TEST(test_short_press_across_millis_wrap);
  RUN_TEST(test_long_hold_across_millis_wrap);
  RUN_TEST(test_is_down_follows_the_debounced_level);
  RUN_TEST(test_is_busy_from_first_contact);
  RUN_TEST(test_is_busy_ends_30_ms_after_release_settles);
  return UNITY_END();
}
