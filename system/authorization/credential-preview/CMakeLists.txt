cmake_minimum_required(VERSION 3.16)

project(NordCredentialPreview LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(NordToolkit CONFIG REQUIRED)

add_executable(nord-credential-preview
    main.cpp
)

target_link_libraries(nord-credential-preview PRIVATE
    Nord::Toolkit
)
