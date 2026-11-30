cmake_minimum_required(VERSION 3.16)
project(heimdall_orbslam3_runner CXX)

set(CMAKE_CXX_STANDARD 14)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

set(ORB_ROOT /opt/ORB_SLAM3)

find_package(OpenCV 4 REQUIRED)
find_package(Eigen3 3.1.0 REQUIRED)
find_package(Pangolin REQUIRED)

add_executable(runner runner.cc)
target_include_directories(runner PRIVATE
  ${ORB_ROOT}
  ${ORB_ROOT}/include
  ${ORB_ROOT}/include/CameraModels
  ${ORB_ROOT}/Thirdparty/Sophus
  ${EIGEN3_INCLUDE_DIR}
  ${OpenCV_INCLUDE_DIRS}
  ${Pangolin_INCLUDE_DIRS})
target_link_libraries(runner
  ${ORB_ROOT}/lib/libORB_SLAM3.so
  ${ORB_ROOT}/Thirdparty/DBoW2/lib/libDBoW2.so
  ${ORB_ROOT}/Thirdparty/g2o/lib/libg2o.so
  ${OpenCV_LIBS}
  ${Pangolin_LIBRARIES}
  -lboost_serialization -lcrypto)
