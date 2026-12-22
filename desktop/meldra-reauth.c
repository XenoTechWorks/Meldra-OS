// SPDX-License-Identifier: GPL-2.0-only
/*
 * meldra-reauth: check that the person at the computer is a given user, through PAM.
 *
 *     meldra-reauth password|fingerprint [USER]
 *
 * GNOME Shell's lock screen normally asks GDM to re-authenticate the user. Meldra starts sessions with
 * greetd instead, so the lock screen runs this helper (see desktop/gnome-shell/meldraReauth.js), and so does
 * recovery mode. It speaks one line per message on standard output:
 *
 *     INFO text       something to show            PROBLEM text    an error to show
 *     ASK text        a question; answer visibly   SECRET text     a question; answer hidden (a password)
 *     OK              authenticated                FAIL            not authenticated
 *
 * and reads one answer per line on standard input. Run by an ordinary user it only ever checks that user
 * (pam_unix then asks the setuid unix_chkpwd, which checks only the caller's own password); only root may name
 * another user. The PAM services are meldra-unlock and meldra-unlock-fingerprint.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <pwd.h>
#include <security/pam_appl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void say(const char *kind, const char *text) {
    // One message per line: PAM messages may contain newlines; the protocol may not.
    printf("%s", kind);
    if (text) {
        putchar(' ');
        for (const char *c = text; *c; c++)
            putchar(*c == '\n' || *c == '\r' ? ' ' : *c);
    }
    putchar('\n');
    fflush(stdout);
}

static char *read_answer(void) {
    char *line = NULL;
    size_t size = 0;
    ssize_t length = getline(&line, &size, stdin);
    if (length < 0) {
        free(line);
        return NULL;
    }
    if (length > 0 && line[length - 1] == '\n')
        line[length - 1] = '\0';
    // PAM frees the answer; copy it into a buffer of exactly its size and wipe the line buffer.
    char *answer = strdup(line);
    explicit_bzero(line, size);
    free(line);
    return answer;
}

static int conversation(int count, const struct pam_message **messages, struct pam_response **responses,
                        void *data) {
    (void) data;
    if (count <= 0 || count > PAM_MAX_NUM_MSG)
        return PAM_CONV_ERR;
    struct pam_response *replies = calloc((size_t) count, sizeof *replies);
    if (!replies)
        return PAM_BUF_ERR;
    for (int i = 0; i < count; i++) {
        const struct pam_message *message = messages[i];
        switch (message->msg_style) {
        case PAM_PROMPT_ECHO_OFF:
        case PAM_PROMPT_ECHO_ON:
            say(message->msg_style == PAM_PROMPT_ECHO_OFF ? "SECRET" : "ASK", message->msg);
            replies[i].resp = read_answer();
            if (!replies[i].resp)
                goto fail;
            break;
        case PAM_ERROR_MSG:
            say("PROBLEM", message->msg);
            break;
        case PAM_TEXT_INFO:
            say("INFO", message->msg);
            break;
        default:
            goto fail;
        }
    }
    *responses = replies;
    return PAM_SUCCESS;
fail:
    for (int i = 0; i < count; i++) {
        if (replies[i].resp) {
            explicit_bzero(replies[i].resp, strlen(replies[i].resp));
            free(replies[i].resp);
        }
    }
    free(replies);
    return PAM_CONV_ERR;
}

int main(int argc, char **argv) {
    if (argc < 2 || argc > 3 || (strcmp(argv[1], "password") && strcmp(argv[1], "fingerprint"))) {
        fprintf(stderr, "usage: %s password|fingerprint [USER]\n", argv[0]);
        return 2;
    }
    const char *service = strcmp(argv[1], "password") ? "meldra-unlock-fingerprint" : "meldra-unlock";
    struct passwd *self = getpwuid(getuid());
    if (!self) {
        say("PROBLEM", "This user is not known to the system");
        say("FAIL", NULL);
        return 1;
    }
    const char *user = self->pw_name;
    if (argc == 3 && strcmp(argv[2], user)) {
        if (getuid() != 0) {
            // Only root may check someone else: anyone else could otherwise probe other users' passwords.
            say("PROBLEM", "Only the user who is logged in can unlock");
            say("FAIL", NULL);
            return 1;
        }
        user = argv[2];
    }
    struct pam_conv conv = {conversation, NULL};
    pam_handle_t *handle = NULL;
    int status = pam_start(service, user, &conv, &handle);
    if (status == PAM_SUCCESS)
        status = pam_authenticate(handle, 0);
    if (status == PAM_SUCCESS)
        status = pam_acct_mgmt(handle, 0);
    if (status != PAM_SUCCESS && status != PAM_CONV_ERR && handle)
        say("PROBLEM", status == PAM_AUTH_ERR ? "Sorry, that didn't work. Please try again."
                                              : pam_strerror(handle, status));
    if (handle)
        pam_end(handle, status);
    say(status == PAM_SUCCESS ? "OK" : "FAIL", NULL);
    return status == PAM_SUCCESS ? 0 : 1;
}
