cmake_minimum_required(VERSION 3.16)
project(NordUserPermission LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(NordToolkit CONFIG REQUIRED)

add_executable(nord-user-permission main.cpp)

target_link_libraries(
    nord-user-permission PRIVATE Nord::Toolkit
)

install(TARGETS nord-user-permission
    RUNTIME DESTINATION bin)
