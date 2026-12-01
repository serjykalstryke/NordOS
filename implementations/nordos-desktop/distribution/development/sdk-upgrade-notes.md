# NordOS Development Environment

## Permanent SDK profiles

Native:
    /ApplicationSpace/NordOS/Development/SDKs/Profiles/Native/usr

Legacy compatibility:
    /ApplicationSpace/NordOS/Development/SDKs/Profiles/LegacyCutefish/usr

Use `nord-dev --profile native` for native NordOS development.
Use `nord-dev --profile legacy` for transitional Cutefish components.

The Native SDK includes Nord Toolkit and Nord Framework.
Projects should not depend on temporary build or staging directories.

## Runtime isolation

Native Framework runtime libraries reside in:
    /usr/lib/nord-desktop-native/

Legacy Framework libraries remain in:
    /usr/lib/x86_64-linux-gnu/

These runtimes must remain separate until the legacy desktop
components have completed their native migration.

## Test environment

For tests requiring English-language collation:

    export LOCPATH="$NORD_SDK_SYSROOT/Testing/locales"
    export LANG=en_US.UTF-8
    export LC_ALL=en_US.UTF-8
    export LANGUAGE=en_US

The SDK locale is generated using localedef and extracted
locale source definitions.

Time zone integration tests read /etc/localtime directly.
Setting TZ alone does not override that behavior.

## Dependency management

Debian archives are currently bootstrap binary inputs,
not the permanent NordOS package format.

The supplemental dependency manifests record additional
SDK provisioning inputs. They are not a complete SDK lockfile.

Permanent SDK file integrity is recorded in sdk-files.sha256.

Automated provisioning of these profiles in future installation
images remains to be completed.

## Validation

- Nord Toolkit: 785 registered tests, zero failures.
- Nord Framework: 65 tests passed.
- Nord Settings: 115 tests passed.
- Nord Compositor: 6 tests passed.
- Nord Installer: compiled and runtime linkage validated.
- Nord Write and Nord Cloud: published release installed.

Graphical smoke testing remains required.

## Installed package versions

```text
cutefish-compositor	1.0~git20261129171524.bebbcf1-1+ci20261129171749+nordgitd990478df04e
nord-desktop-native	0.1.0~preview1+norddev20261201210013+depfix1
nord-installer	0.1.0+norddev20261201210018+depfix1
nord-toolkit-sdk	1.0+git76e2924a4953
nord-write	0.4.1+git3b41d6b76994+nordos1
nordos-cloud	0.4.1+git3b41d6b76994+nordos1
```
