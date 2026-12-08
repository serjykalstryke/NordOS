################################################################################
#
# xdg-desktop-portal
#
################################################################################

XDG_DESKTOP_PORTAL_VERSION = 1.20.4
XDG_DESKTOP_PORTAL_SOURCE = xdg-desktop-portal-$(XDG_DESKTOP_PORTAL_VERSION).tar.xz
XDG_DESKTOP_PORTAL_SITE = https://github.com/flatpak/xdg-desktop-portal/releases/download/$(XDG_DESKTOP_PORTAL_VERSION)
XDG_DESKTOP_PORTAL_LICENSE = LGPL-2.0+
XDG_DESKTOP_PORTAL_DEPENDENCIES = \
	host-pkgconf \
	host-libglib2 \
	libglib2 \
	libfuse3 \
	gdk-pixbuf \
	json-glib \
	pipewire \
	systemd \
	dbus \
	bubblewrap \
	gstreamer1 \
	gst1-plugins-base

XDG_DESKTOP_PORTAL_CONF_OPTS = \
	-Dtests=disabled \
	-Dinstalled-tests=false \
	-Ddocumentation=disabled \
	-Dman-pages=disabled \
	-Dflatpak-interfaces=disabled \
	-Dgeoclue=disabled \
	-Dgudev=disabled \
	-Dsystemd=enabled \
	-Dsandboxed-image-validation=enabled \
	-Dsandboxed-sound-validation=enabled

$(eval $(meson-package))
