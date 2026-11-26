if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

set(CMAKE_CXX_FLAGS "-Wall -Wextra")
set(CMAKE_CXX_FLAGS_DEBUG "-g")
set(CMAKE_CXX_FLAGS_RELEASE "-O3")

add_library(fpg SHARED fpg.cpp)
find_package(DynamoRIO)
if (NOT DynamoRIO_FOUND)
  message(FATAL_ERROR "DynamoRIO package required to build")
endif(NOT DynamoRIO_FOUND)
configure_DynamoRIO_client(fpg)
use_DynamoRIO_extension(fpg drmgr)
use_DynamoRIO_extension(fpg drutil)
use_DynamoRIO_extension(fpg droption) 

# Exercise the actual DR callbacks on deliberately nonzero raw storage. The old
# assignment-to-unconstructed-std::map implementation crashes deterministically.
# Run inside the SCI Docker build, so an invalid profiler is never published.
get_filename_component(FPG_DR_ROOT "${DynamoRIO_DIR}" DIRECTORY)
add_custom_target(check_fpg_thread_storage ALL
    COMMAND "${FPG_DR_ROOT}/bin64/drrun" -c $<TARGET_FILE:fpg>
            -test_poison_thread_storage
            -output "${CMAKE_CURRENT_BINARY_DIR}/thread_storage_test.bbfp"
            -pcmap_output "${CMAKE_CURRENT_BINARY_DIR}/thread_storage_test.pcmap"
            -- /bin/true
    DEPENDS fpg
    VERBATIM)
