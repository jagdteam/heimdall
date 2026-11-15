// Averages accelerometer samples into one steady gravity reference, free of Arduino code.
#ifndef REFERENCE_AVERAGER_H
#define REFERENCE_AVERAGER_H

// Adds up samples and reports their mean per axis. One sample is noisy (and wild while the
// board is shaking), so the node arms on the mean of many.
class ReferenceAverager {
 public:
  // Forgets every sample added so far.
  void reset();

  // Adds one accelerometer sample.
  void add(float x, float y, float z);

  // Returns how many samples have been added since the last reset.
  int count() const { return count_; }

  // Writes the mean of the samples to outX, outY, outZ and returns true.
  // Returns false, leaving the outputs alone, when no sample was added.
  bool mean(float& outX, float& outY, float& outZ) const;

 private:
  int count_ = 0;
  float sumX_ = 0.0f;
  float sumY_ = 0.0f;
  float sumZ_ = 0.0f;
};

#endif
