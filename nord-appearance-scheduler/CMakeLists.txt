
cmake_minimum_required(VERSION 3.22)
project(nord-appearance-scheduler LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(NordToolkit REQUIRED)

set(SCHEDULE_DIR
    ${CMAKE_CURRENT_SOURCE_DIR}/../cutefish-services/schedule)

add_executable(nord-appearance-scheduler
    main.cpp
    ${SCHEDULE_DIR}/scheduledfeature.cpp
    ${SCHEDULE_DIR}/scheduleutils.cpp
)

target_include_directories(nord-appearance-scheduler
    PRIVATE ${SCHEDULE_DIR})

target_compile_definitions(nord-appearance-scheduler
    PRIVATE NORD_NATIVE_SCHEDULE)

target_link_libraries(nord-appearance-scheduler
    PRIVATE Nord::ToolkitBase)

include(GNUInstallDirs)

install(TARGETS nord-appearance-scheduler
    DESTINATION ${CMAKE_INSTALL_BINDIR})
