// The arming sequence and tamper rules of the node, free of Arduino code so they are tested on the host.
#ifndef ARM_SEQUENCE_H
#define ARM_SEQUENCE_H

#include <arm_record.h>
#include <button_tracker.h>
#include <reference_averager.h>
#include <stdint.h>
#include <tamper_detector.h>

// Where the arming sequence is: not running, waiting for the board to settle, or averaging.
enum class ArmPhase { Idle, Settling, Averaging };

// What a call just caused, for the caller to print and save.
enum class ArmEvent {
  None,
  ArmingStarted,
  Armed,
  Rearmed,
  ArmFailed,
  Disarmed,
  Tampered,
  SensorLost,
  BootCheckSkipped
};

const uint32_t kArmSettleMs = 1000;  // after a press, wait for the shaken board to settle
const int kArmAverageSamples = 25;   // samples averaged into the reference (0.5 s at 20 ms)
const int kSensorLostSamples = 25;   // failed reads in a row that count as tamper (0.5 s)

// Holds the arm record in RAM and decides, from button events and accelerometer samples,
// when the node arms, disarms or raises tamper.
class ArmSequence {
 public:
  // Sets the in-RAM record, as read from flash at boot.
  void load(const ArmRecord& saved);

  // Adds one boot-check sample; ok is false when the read failed (the sample is skipped).
  void addBootSample(bool ok, float x, float y, float z);

  // Ends the boot check. Returns None when the node is not armed or tamper is already set
  // (a saved tamper skips the check), Tampered when the mean of the samples is over the angle
  // limit from the reference, BootCheckSkipped when armed with no ok sample, else None.
  ArmEvent finishBootCheck();

  // Feeds a button event. A short press while Idle starts arming (ArmingStarted); during
  // arming it is ignored. A hold in any phase goes to Idle and disarms (Disarmed).
  ArmEvent onButton(ButtonEvent e, uint32_t nowMs);

  // Feeds one accelerometer sample; call it every 20 ms in every phase. While arming it
  // settles, then averages, then finishes (Armed, Rearmed or ArmFailed). While armed and idle
  // it skips the sample if buttonDown, counts failed reads (SensorLost) and checks tilt and
  // jolt (Tampered).
  ArmEvent onSample(bool ok, float x, float y, float z, bool buttonDown, uint32_t nowMs);

  // Sets tamper in RAM, used when a flash save fails.
  void markTamper() { record_.tamper = true; }

  // Returns the phase of the arming sequence.
  ArmPhase phase() const { return phase_; }

  // Returns the arm record held in RAM.
  const ArmRecord& record() const { return record_; }

  // Returns the angle in degrees of the sample that last tripped tamper.
  float lastAngleDeg() const { return lastAngleDeg_; }

  // Returns the jolt of the sample that last tripped tamper (NAN for a boot check or a lost sensor).
  float lastJoltG() const { return lastJoltG_; }

  // Returns the angle in degrees between this reading and the saved reference.
  float angleFromReference(float x, float y, float z) const;

 private:
  // Returns the jolt of this reading against the size of the saved reference.
  float joltFromReference(float x, float y, float z) const;

  // Moves Settling on to Averaging once kArmSettleMs have passed.
  void stepSettling(uint32_t nowMs);

  // Adds one arming sample and finishes the sequence after kArmAverageSamples calls.
  ArmEvent stepAveraging(bool ok, float x, float y, float z);

  // Checks one sample of an armed, idle, untampered node.
  ArmEvent checkTamper(bool ok, float x, float y, float z);

  ArmRecord record_;
  ArmPhase phase_ = ArmPhase::Idle;
  uint32_t phaseStartMs_ = 0;  // when the sequence started
  int armCalls_ = 0;           // sample calls made while averaging
  int failedRun_ = 0;          // failed reads in a row while armed
  float lastAngleDeg_ = 0.0f;
  float lastJoltG_ = 0.0f;
  ReferenceAverager averager_;      // arming samples
  ReferenceAverager bootAverager_;  // boot-check samples
  TamperDetector detector_;
};

#endif
