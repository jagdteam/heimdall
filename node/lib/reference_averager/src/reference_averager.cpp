// Averages accelerometer samples into one steady gravity reference.
#include "reference_averager.h"

void ReferenceAverager::reset() {
  count_ = 0;
  sumX_ = 0.0f;
  sumY_ = 0.0f;
  sumZ_ = 0.0f;
}

void ReferenceAverager::add(float x, float y, float z) {
  sumX_ += x;
  sumY_ += y;
  sumZ_ += z;
  ++count_;
}

bool ReferenceAverager::mean(float& outX, float& outY, float& outZ) const {
  if (count_ == 0) {
    return false;
  }
  outX = sumX_ / static_cast<float>(count_);
  outY = sumY_ / static_cast<float>(count_);
  outZ = sumZ_ / static_cast<float>(count_);
  return true;
}
