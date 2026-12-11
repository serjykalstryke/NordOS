#include "admin_auth.h"

#include <security/pam_misc.h>
#include <stdio.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (geteuid() != 0) {
        fprintf(stderr,
            "Administrative system authority required.\n");
        return 1;
    }

    if (argc != 2) {
        fprintf(stderr,
            "Usage: nord-admin-authenticate USERNAME\n");
        return 2;
    }

    if (!isatty(STDIN_FILENO) ||
        !isatty(STDERR_FILENO)) {
        fprintf(stderr,
            "Trusted interactive console required.\n");
        return 1;
    }

    const struct pam_conv conversation = {
        misc_conv,
        NULL
    };

    if (!nord_admin_authenticate(
            argv[1], &conversation)) {

        fprintf(stderr, "Authentication denied.\n");
        return 1;
    }

    puts("Administrator authenticated.");
    return 0;
}
