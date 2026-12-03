// Monocular ORB-SLAM3 runner with no GUI.
//
//   runner <vocabulary> <settings.yaml> <width> <height> <fps>
//
// stdin : raw BGR24 frames back to back (width*height*3 bytes each), EOF ends.
// stdout: JSON lines only (per-frame pose line, periodic map point lines),
//         each with "map": the id of the map a posed frame was tracked in,
//         or of the current map on a point line (null if none).
// stderr: everything ORB-SLAM3 prints.

#include <unistd.h>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <string>
#include <vector>

#include <opencv2/core/core.hpp>

#include "Atlas.h"
#include "Map.h"
#include "MapPoint.h"
#include "System.h"

namespace {

const size_t kMaxPoints = 20000;
const int kPointsEvery = 15;

FILE* g_out = nullptr;

const char* StateName(int s) {
  switch (s) {
    case -1: return "SYSTEM_NOT_READY";
    case 0: return "NO_IMAGES_YET";
    case 1: return "NOT_INITIALIZED";
    case 2: return "OK";
    case 3: return "RECENTLY_LOST";
    case 4: return "LOST";
    case 5: return "OK_KLT";
    default: return "LOST";
  }
}

// JSON has no NaN/Inf; print them as 0 so every line stays valid.
void PrintNum(float v) {
  if (!std::isfinite(v)) v = 0.f;
  fprintf(g_out, "%.9g", v);
}

// ORB-SLAM3 starts a new map (with a new id) when it loses tracking for good,
// so the reader can tell one map's poses and points from another's.
void PrintMapId(ORB_SLAM3::Map* map) {
  if (map) {
    fprintf(g_out, "%lu", map->GetId());
  } else {
    fputs("null", g_out);
  }
}

// The id of the map this frame was tracked in, read from one of the map points
// it was tracked with, or -1 when there is none. The frame loop never asks the
// atlas: Atlas::GetCurrentMap takes the lock its mapping thread uses and can
// wait on, or even create, a map, which changed how ORB-SLAM3 tracked when it
// was asked on every frame or on every change of tracking state (2026-11-30).
long TrackedMapId(ORB_SLAM3::System& slam) {
  for (ORB_SLAM3::MapPoint* p : slam.GetTrackedMapPoints()) {
    if (!p || p->isBad()) continue;
    ORB_SLAM3::Map* map = p->GetMap();
    if (map) return (long)map->GetId();
  }
  return -1;
}

void EmitPoints(ORB_SLAM3::System& slam, int frame) {
  std::vector<ORB_SLAM3::MapPoint*> pts;
  ORB_SLAM3::Map* map = slam.GetAtlas()->GetCurrentMap();
  if (map) pts = map->GetAllMapPoints();
  fprintf(g_out, "{\"i\":%d,\"map\":", frame);
  PrintMapId(map);
  fputs(",\"points\":[", g_out);
  size_t n = 0;
  for (ORB_SLAM3::MapPoint* p : pts) {
    if (!p || p->isBad()) continue;
    if (n >= kMaxPoints) break;
    Eigen::Vector3f w = p->GetWorldPos();
    if (n) fputc(',', g_out);
    fputc('[', g_out);
    PrintNum(w[0]);
    fputc(',', g_out);
    PrintNum(w[1]);
    fputc(',', g_out);
    PrintNum(w[2]);
    fputc(']', g_out);
    ++n;
  }
  fputs("]}\n", g_out);
  fflush(g_out);
}

// One frame's line: its index, time, tracking state, the camera-to-world pose
// when it was tracked (null otherwise), and the map it was tracked in.
void EmitFrame(ORB_SLAM3::System& slam, int frame, double t, const Sophus::SE3f& Tcw, int state) {
  const bool tracked = state == 2 || state == 5;
  fprintf(g_out, "{\"i\":%d,\"t\":%.6f,\"state\":\"%s\",\"pose\":", frame, t, StateName(state));
  if (tracked) {
    Eigen::Matrix4f Twc = Tcw.inverse().matrix();
    fputc('[', g_out);
    for (int r = 0; r < 4; ++r) {
      for (int c = 0; c < 4; ++c) {
        if (r || c) fputc(',', g_out);
        PrintNum(Twc(r, c));
      }
    }
    fputc(']', g_out);
  } else {
    fputs("null", g_out);
  }
  // Only a frame with a pose has a map; the others say null.
  const long map_id = tracked ? TrackedMapId(slam) : -1;
  fputs(",\"map\":", g_out);
  if (map_id >= 0) {
    fprintf(g_out, "%ld", map_id);
  } else {
    fputs("null", g_out);
  }
  fputs("}\n", g_out);
  fflush(g_out);
}

bool ReadFull(unsigned char* buf, size_t len) {
  size_t got = 0;
  while (got < len) {
    size_t r = fread(buf + got, 1, len - got, stdin);
    if (r == 0) return false;
    got += r;
  }
  return true;
}

}  // namespace

int main(int argc, char** argv) {
  if (argc != 6) {
    fprintf(stderr, "usage: %s <vocabulary> <settings.yaml> <width> <height> <fps>\n", argv[0]);
    return 2;
  }
  // Keep a private handle on the real stdout for JSON, then point fd 1 and
  // std::cout at stderr so nothing else can reach stdout.
  g_out = fdopen(dup(STDOUT_FILENO), "w");
  if (!g_out) return 2;
  dup2(STDERR_FILENO, STDOUT_FILENO);
  std::cout.rdbuf(std::cerr.rdbuf());

  const int width = std::atoi(argv[3]);
  const int height = std::atoi(argv[4]);
  const double fps = std::atof(argv[5]);
  if (width <= 0 || height <= 0 || fps <= 0) {
    fprintf(stderr, "width, height and fps must be positive\n");
    return 2;
  }

  ORB_SLAM3::System slam(argv[1], argv[2], ORB_SLAM3::System::MONOCULAR, false);

  const size_t frame_bytes = (size_t)width * height * 3;
  std::vector<unsigned char> buf(frame_bytes);
  int i = 0;
  while (ReadFull(buf.data(), frame_bytes)) {
    cv::Mat img(height, width, CV_8UC3, buf.data());
    const double t = i / fps;
    Sophus::SE3f Tcw = slam.TrackMonocular(img, t);
    EmitFrame(slam, i, t, Tcw, slam.GetTrackingState());
    if (i % kPointsEvery == kPointsEvery - 1) EmitPoints(slam, i);
    ++i;
  }

  EmitPoints(slam, i > 0 ? i - 1 : 0);
  slam.Shutdown();
  fflush(g_out);
  return 0;
}
