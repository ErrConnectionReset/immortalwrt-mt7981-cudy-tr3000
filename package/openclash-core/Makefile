include $(TOPDIR)/rules.mk

# 使用 Mihomo 官方 Linux ARM64 正式版，升级时同步更新版本号和压缩包 SHA256。
PKG_NAME:=openclash-core
PKG_VERSION:=1.19.35
PKG_RELEASE:=1
PKG_SOURCE:=mihomo-linux-arm64-v$(PKG_VERSION).gz
PKG_SOURCE_URL:=https://github.com/MetaCubeX/mihomo/releases/download/v$(PKG_VERSION)/
PKG_HASH:=c905e5b269be631c0b0335ea23e26693d168f01ffc6bedcd818f6e7fa86fcf94
PKG_LICENSE:=GPL-3.0-only
# 上游已剥离符号，保持二进制与校验过的发布物一致。
RSTRIP:=:

include $(INCLUDE_DIR)/package.mk

define Package/openclash-core
  SECTION:=net
  CATEGORY:=Network
  TITLE:=Mihomo core for OpenClash
  URL:=https://github.com/MetaCubeX/mihomo
  DEPENDS:=@aarch64 @PACKAGE_luci-app-openclash
endef

define Build/Prepare
	gzip -dc $(DL_DIR)/$(PKG_SOURCE) > $(PKG_BUILD_DIR)/clash_meta
endef

define Build/Configure
endef

define Build/Compile
endef

# 放入 OpenClash 默认内核目录，不修改订阅、服务启用状态或在线升级设置。
define Package/openclash-core/install
	$(INSTALL_DIR) $(1)/etc/openclash/core
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/clash_meta $(1)/etc/openclash/core/
endef

$(eval $(call BuildPackage,openclash-core))
