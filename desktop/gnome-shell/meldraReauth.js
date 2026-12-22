// SPDX-License-Identifier: GPL-2.0-or-later
// Meldra OS: unlocking GNOME Shell's lock screen without GDM.
//
// GNOME Shell asks GDM to re-authenticate the user at the lock screen (Gdm.Client and its UserVerifier D-Bus
// proxy). Meldra starts sessions with greetd, so there is no GDM to ask. This module stands in for that client:
// ShellUserVerifier (js/gdm/util.js) drives it exactly as it drives GDM's, and each conversation is a run of
// meldra-reauth (desktop/meldra-reauth.c), which checks the logged-in user through PAM and reports PAM's
// messages one per line. GDM is used as before whenever it is running.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import * as Signals from '../misc/signals.js';

const HELPER = '/usr/libexec/meldra/meldra-reauth';
// GDM's service names, as ShellUserVerifier uses them, to meldra-reauth's.
const SERVICES = {'gdm-password': 'password', 'gdm-fingerprint': 'fingerprint'};

/** @returns {boolean} whether GDM owns its name on the system bus */
export function gdmIsRunning() {
    try {
        const reply = Gio.DBus.system.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus',
            'org.freedesktop.DBus', 'NameHasOwner', new GLib.Variant('(s)', ['org.gnome.DisplayManager']),
            new GLib.VariantType('(b)'), Gio.DBusCallFlags.NONE, -1, null);
        return reply.deepUnpack()[0];
    } catch {
        return false;
    }
}

/** @returns {boolean} whether the lock screen can be unlocked without GDM */
export function isAvailable() {
    return GLib.file_test(HELPER, GLib.FileTest.IS_EXECUTABLE);
}

// GDM ends a successful re-authentication by asking logind to unlock the session; its Unlock signal is what
// dismisses the lock screen (js/ui/screenShield.js). Do the same.
function unlockSession() {
    Gio.DBus.system.call('org.freedesktop.login1', '/org/freedesktop/login1/session/auto',
        'org.freedesktop.login1.Session', 'Unlock', null, null, Gio.DBusCallFlags.NONE, -1, null,
        (connection, result) => {
            try {
                connection.call_finish(result);
            } catch (e) {
                logError(e, 'meldra-reauth: could not unlock the session');
            }
        });
}

// ShellUserVerifier watches the connection for 'closed'; a helper conversation has no connection to lose.
class Connection extends Signals.EventEmitter {}

class Conversation {
    constructor(verifier, service, kind) {
        this._verifier = verifier;
        this._service = service;
        this._cancelled = false;
        this._finished = false;
        this._process = Gio.Subprocess.new([HELPER, kind],
            Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE);
        this._input = this._process.get_stdin_pipe();
        this._output = new Gio.DataInputStream({base_stream: this._process.get_stdout_pipe()});
        this._readLine();
    }

    _readLine() {
        this._output.read_line_async(GLib.PRIORITY_DEFAULT, null, (stream, result) => {
            let line = null;
            try {
                [line] = stream.read_line_finish_utf8(result);
            } catch (e) {
                logError(e, 'meldra-reauth');
            }
            if (this._cancelled)
                return;
            if (line === null) {
                this._finish('conversation-stopped');
                return;
            }
            const space = line.indexOf(' ');
            const kind = space < 0 ? line : line.slice(0, space);
            const text = space < 0 ? '' : line.slice(space + 1);
            const emit = (...args) => this._verifier.emit(...args);
            switch (kind) {
            case 'INFO': emit('info', this._service, text); break;
            case 'PROBLEM': emit('problem', this._service, text); break;
            case 'ASK': emit('info-query', this._service, text); break;
            case 'SECRET': emit('secret-info-query', this._service, text); break;
            case 'OK':
                this._finish('verification-complete');
                unlockSession();
                return;
            case 'FAIL': this._finish('conversation-stopped'); return;
            }
            this._readLine();
        });
    }

    _finish(signal) {
        if (this._finished)
            return;
        this._finished = true;
        this._verifier._conversationEnded(this._service, this);
        this._verifier.emit(signal, this._service);
    }

    answer(text) {
        if (this._finished)
            return;
        const bytes = new TextEncoder().encode(`${text}\n`);
        this._input.write_all_async(bytes, GLib.PRIORITY_DEFAULT, null, (stream, result) => {
            try {
                stream.write_all_finish(result);
            } catch (e) {
                if (!this._cancelled)
                    logError(e, 'meldra-reauth');
            }
        });
    }

    cancel() {
        this._cancelled = true;
        this._finished = true;
        this._process.force_exit();
    }
}

class UserVerifier extends Signals.EventEmitter {
    constructor(userName) {
        super();
        this._userName = userName;
        this._conversations = new Map();
        this._connection = new Connection();
    }

    get_connection() {
        return this._connection;
    }

    _conversationEnded(service, conversation) {
        if (this._conversations.get(service) === conversation)
            this._conversations.delete(service);
    }

    call_begin_verification_for_user(service, userName, _cancellable) {
        this._conversations.get(service)?.cancel();
        this._conversations.delete(service);
        const kind = SERVICES[service];
        if (!kind || userName !== GLib.get_user_name()) {
            // Smartcards, and anyone other than the person logged in, are not something this can check.
            this.emit('service-unavailable', service, '');
            return Promise.resolve();
        }
        this._conversations.set(service, new Conversation(this, service, kind));
        this.emit('conversation-started', service);
        return Promise.resolve();
    }

    call_begin_verification(service, cancellable) {
        return this.call_begin_verification_for_user(service, this._userName, cancellable);
    }

    call_answer_query(service, answer, _cancellable, _callback) {
        this._conversations.get(service)?.answer(answer);
    }

    call_cancel_sync(_cancellable) {
        for (const conversation of this._conversations.values())
            conversation.cancel();
        this._conversations.clear();
        return true;
    }
}

/** A stand-in for Gdm.Client with what the lock screen uses. */
export class Client {
    set_enabled_extensions(_extensions) {
    }

    open_reauthentication_channel(userName, _cancellable) {
        return Promise.resolve(new UserVerifier(userName));
    }

    get_user_verifier(_cancellable) {
        return Promise.resolve(new UserVerifier(GLib.get_user_name()));
    }
}
