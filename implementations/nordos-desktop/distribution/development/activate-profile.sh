case "${1:-native}" in
    native)
        export NORD_BUILD_PROFILE=Native
        ;;
    legacy)
        export NORD_BUILD_PROFILE=LegacyCutefish
        ;;
    *)
        echo "Unknown Nord SDK profile."
        return 2
        ;;
esac

export NORD_SDK_ROOT="/ApplicationSpace/NordOS/Development/SDKs/Profiles/$NORD_BUILD_PROFILE"

export NORD_SDK_PREFIX="$NORD_SDK_ROOT/usr"

NORD_MULTIARCH="$NORD_SDK_PREFIX/lib/x86_64-linux-gnu"

export PKG_CONFIG_SYSROOT_DIR="$NORD_SDK_ROOT"

export PKG_CONFIG_LIBDIR="$NORD_MULTIARCH/pkgconfig:$NORD_SDK_PREFIX/lib/pkgconfig:$NORD_SDK_PREFIX/share/pkgconfig"

export PKG_CONFIG_PATH=""
export PKG_CONFIG_ALLOW_SYSTEM_CFLAGS=1
export PKG_CONFIG_ALLOW_SYSTEM_LIBS=1

unset PKG_CONFIG_SYSTEM_INCLUDE_PATH
unset PKG_CONFIG_SYSTEM_LIBRARY_PATH

export CMAKE_PREFIX_PATH="$NORD_SDK_PREFIX"

export CMAKE_LIBRARY_PATH="$NORD_MULTIARCH:$NORD_SDK_PREFIX/lib"

export CPATH="$NORD_SDK_PREFIX/include:$NORD_SDK_PREFIX/include/x86_64-linux-gnu:$NORD_SDK_PREFIX/include/freetype2:$NORD_SDK_PREFIX/include/harfbuzz:$NORD_SDK_PREFIX/include/libpng16"

export LIBRARY_PATH="$NORD_MULTIARCH:$NORD_SDK_PREFIX/lib"

if [[ "$NORD_BUILD_PROFILE" == Native ]]; then
    export FONTCONFIG_FILE="$NORD_SDK_ROOT/Testing/fonts.conf"
    export FONTCONFIG_PATH=/etc/fonts
fi

echo "Nord SDK profile: $NORD_BUILD_PROFILE"
echo "SDK: $NORD_SDK_PREFIX"
