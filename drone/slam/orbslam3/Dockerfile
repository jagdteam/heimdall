# ORB-SLAM3 monocular runner for the Heimdall drone mapping demo.
# Build: docker build -t heimdall-orbslam3 drone/slam/orbslam3
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential cmake git ca-certificates pkg-config \
        libopencv-dev libeigen3-dev libboost-serialization-dev libssl-dev \
        libgl1-mesa-dev libglew-dev libepoxy-dev libwayland-dev libxkbcommon-dev \
        wayland-protocols \
    && rm -rf /var/lib/apt/lists/*

# Pangolin v0.8 (commit aff6883c83f3fd7e8268a9715e84266c42e2efe3). ORB-SLAM3
# links it even with the viewer off. No GUI is ever opened at runtime.
RUN git clone https://github.com/stevenlovegrove/Pangolin.git /opt/Pangolin \
    && cd /opt/Pangolin \
    && git checkout aff6883c83f3fd7e8268a9715e84266c42e2efe3 \
    && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
        -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_TOOLS=OFF \
        -DBUILD_PANGOLIN_PYTHON=OFF -DBUILD_PANGOLIN_VIDEO=OFF \
    && cmake --build build -j4 \
    && cmake --install build \
    && ldconfig

# ORB-SLAM3, upstream master commit 4452a3c4ab75b1cde34e5505a36ec3f9edcdc4c4.
RUN git clone https://github.com/UZ-SLAMLab/ORB_SLAM3.git /opt/ORB_SLAM3 \
    && cd /opt/ORB_SLAM3 \
    && git checkout 4452a3c4ab75b1cde34e5505a36ec3f9edcdc4c4

WORKDIR /opt/ORB_SLAM3

# Upstream pins C++11 but the code needs C++14 with Eigen 3.4 / modern GCC.
# Drop -march=native everywhere (CMakeLists, DBoW2, g2o) so the image is the
# same on arm64 and x86_64 and does not depend on the CPU that built it.
# Also add a public accessor for the atlas so the runner can read map points.
RUN sed -i 's/-std=c++11/-std=c++14/g' CMakeLists.txt \
    && sed -i 's/ *-march=native//g' CMakeLists.txt Thirdparty/DBoW2/CMakeLists.txt Thirdparty/g2o/CMakeLists.txt \
    && sed -i 's/^\(\s*\)Sophus::SE3f TrackMonocular(/\1Atlas* GetAtlas() { return mpAtlas; }\n\1Sophus::SE3f TrackMonocular(/' include/System.h \
    && ! grep -rn "march=native" CMakeLists.txt Thirdparty/DBoW2/CMakeLists.txt Thirdparty/g2o/CMakeLists.txt \
    && grep -n "GetAtlas" include/System.h

RUN for d in Thirdparty/DBoW2 Thirdparty/g2o; do \
        cmake -S $d -B $d/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS="-std=c++14" \
        && cmake --build $d/build -j4 || exit 1; \
    done \
    && cd Vocabulary && tar -xzf ORBvoc.txt.tar.gz

RUN cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build --target ORB_SLAM3 -j2

COPY runner.cc CMakeLists.txt tello.yaml /opt/runner/
RUN cmake -S /opt/runner -B /opt/runner/build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build /opt/runner/build -j4 \
    && cp /opt/runner/build/runner /usr/local/bin/runner \
    && mkdir -p /opt/heimdall && cp /opt/runner/tello.yaml /opt/heimdall/tello.yaml \
    && ln -s /opt/ORB_SLAM3/Vocabulary/ORBvoc.txt /opt/heimdall/ORBvoc.txt

ENTRYPOINT ["/usr/local/bin/runner"]
CMD ["/opt/heimdall/ORBvoc.txt", "/opt/heimdall/tello.yaml", "960", "720", "30"]
