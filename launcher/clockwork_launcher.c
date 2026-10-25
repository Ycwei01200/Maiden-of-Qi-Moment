#ifndef UNICODE
#define UNICODE
#endif
#define _UNICODE
#define COBJMACROS
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0601
#endif
#ifndef _WIN32_IE
#define _WIN32_IE 0x0700
#endif

#include <windows.h>
#include <shellapi.h>
#include <propsys.h>
#include <shobjidl.h>
#include <string.h>
#include <wchar.h>

#define APP_TITLE L"Clockwork PDF"
#define APP_USER_MODEL_ID L"ClockworkPDF.App"
#define SET_SHORTCUT_APP_ID_ARGUMENT L"--set-shortcut-appid"
#define MAX_WINDOWS_COMMAND_LENGTH 32767u

static const IID IID_IPropertyStoreForShortcut = {
    0x886d8eeb, 0x8cf2, 0x4446, {0x8d, 0x02, 0xcd, 0xba, 0x1d, 0xbd, 0xcf, 0x99}
};
static const PROPERTYKEY APP_USER_MODEL_ID_PROPERTY = {
    {0x9f4c2855, 0x9f79, 0x4b39, {0xa8, 0xd0, 0xe1, 0xd4, 0x2d, 0xe1, 0xd5, 0xf3}}, 5
};

typedef struct {
    WCHAR *data;
    size_t capacity;
    size_t length;
} StringBuilder;

static BOOL append_char(StringBuilder *builder, WCHAR value) {
    if (builder->length + 1 >= builder->capacity) {
        return FALSE;
    }
    builder->data[builder->length++] = value;
    builder->data[builder->length] = L'\0';
    return TRUE;
}

static BOOL append_repeated(StringBuilder *builder, WCHAR value, size_t count) {
    size_t index;
    for (index = 0; index < count; ++index) {
        if (!append_char(builder, value)) {
            return FALSE;
        }
    }
    return TRUE;
}

/* Quote one argument using the rules understood by the Windows CRT. */
static BOOL append_quoted_argument(StringBuilder *builder, const WCHAR *argument) {
    const WCHAR *cursor = argument;
    if (!append_char(builder, L'"')) {
        return FALSE;
    }

    while (*cursor != L'\0') {
        size_t backslashes = 0;
        while (*cursor == L'\\') {
            ++backslashes;
            ++cursor;
        }

        if (*cursor == L'"') {
            if (!append_repeated(builder, L'\\', (backslashes * 2) + 1) ||
                !append_char(builder, L'"')) {
                return FALSE;
            }
            ++cursor;
        } else if (*cursor == L'\0') {
            if (!append_repeated(builder, L'\\', backslashes * 2)) {
                return FALSE;
            }
        } else {
            if (!append_repeated(builder, L'\\', backslashes) ||
                !append_char(builder, *cursor)) {
                return FALSE;
            }
            ++cursor;
        }
    }

    return append_char(builder, L'"');
}

static WCHAR *module_directory(void) {
    DWORD capacity = MAX_PATH;
    WCHAR *path = NULL;

    for (;;) {
        DWORD length;
        WCHAR *slash;

        path = (WCHAR *)HeapAlloc(GetProcessHeap(), 0, (SIZE_T)capacity * sizeof(WCHAR));
        if (path == NULL) {
            return NULL;
        }

        length = GetModuleFileNameW(NULL, path, capacity);
        if (length == 0) {
            HeapFree(GetProcessHeap(), 0, path);
            return NULL;
        }
        if (length >= capacity - 1) {
            HeapFree(GetProcessHeap(), 0, path);
            path = NULL;
            if (capacity >= 32768u) {
                return NULL;
            }
            capacity *= 2;
            if (capacity > 32768u) {
                capacity = 32768u;
            }
            continue;
        }

        slash = wcsrchr(path, L'\\');
        if (slash == NULL) {
            HeapFree(GetProcessHeap(), 0, path);
            return NULL;
        }
        if (slash == path + 2 && path[1] == L':') {
            slash[1] = L'\0';
        } else {
            *slash = L'\0';
        }
        return path;
    }
}

static WCHAR *join_runtime_python(const WCHAR *directory) {
    static const WCHAR suffix[] = L"\\runtime\\pythonw.exe";
    size_t directory_length = wcslen(directory);
    size_t suffix_length = (sizeof(suffix) / sizeof(suffix[0])) - 1;
    WCHAR *path = (WCHAR *)HeapAlloc(
        GetProcessHeap(), 0, (directory_length + suffix_length + 1) * sizeof(WCHAR));
    if (path == NULL) {
        return NULL;
    }
    memcpy(path, directory, directory_length * sizeof(WCHAR));
    memcpy(path + directory_length, suffix, (suffix_length + 1) * sizeof(WCHAR));
    return path;
}

static WCHAR *make_python_command_line(const WCHAR *python_path, int argc, WCHAR **argv) {
    size_t capacity = (wcslen(python_path) * 2) + 64;
    size_t index;
    WCHAR *buffer;
    StringBuilder builder;

    if (capacity > MAX_WINDOWS_COMMAND_LENGTH) {
        return NULL;
    }
    for (index = 1; index < (size_t)argc; ++index) {
        size_t argument_length = wcslen(argv[index]);
        size_t extra = (argument_length * 2) + 4;
        if (extra > MAX_WINDOWS_COMMAND_LENGTH ||
            capacity > MAX_WINDOWS_COMMAND_LENGTH - extra) {
            return NULL;
        }
        capacity += (argument_length * 2) + 4;
    }
    if (capacity > MAX_WINDOWS_COMMAND_LENGTH) {
        return NULL;
    }

    buffer = (WCHAR *)HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, capacity * sizeof(WCHAR));
    if (buffer == NULL) {
        return NULL;
    }
    builder.data = buffer;
    builder.capacity = capacity;
    builder.length = 0;

    if (!append_quoted_argument(&builder, python_path) ||
        !append_char(&builder, L' ') ||
        !append_quoted_argument(&builder, L"-m") ||
        !append_char(&builder, L' ') ||
        !append_quoted_argument(&builder, L"clockwork_pdf")) {
        HeapFree(GetProcessHeap(), 0, buffer);
        return NULL;
    }

    for (index = 1; index < (size_t)argc; ++index) {
        if (!append_char(&builder, L' ') ||
            !append_quoted_argument(&builder, argv[index])) {
            HeapFree(GetProcessHeap(), 0, buffer);
            return NULL;
        }
    }
    return buffer;
}

static int set_shortcut_app_user_model_id(const WCHAR *shortcut_path) {
    IPropertyStore *property_store = NULL;
    PROPVARIANT value;
    HRESULT initialize_result;
    HRESULT result;
    BOOL should_uninitialize = FALSE;

    initialize_result = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    if (SUCCEEDED(initialize_result) || initialize_result == S_FALSE) {
        should_uninitialize = TRUE;
    } else if (initialize_result != RPC_E_CHANGED_MODE) {
        return 1;
    }

    result = SHGetPropertyStoreFromParsingName(
        shortcut_path,
        NULL,
        GPS_READWRITE,
        &IID_IPropertyStoreForShortcut,
        (void **)&property_store);
    if (FAILED(result)) {
        goto cleanup;
    }

    PropVariantInit(&value);
    value.vt = VT_LPWSTR;
    value.pwszVal = (LPWSTR)CoTaskMemAlloc(sizeof(WCHAR) * (wcslen(APP_USER_MODEL_ID) + 1));
    if (value.pwszVal == NULL) {
        result = E_OUTOFMEMORY;
    } else {
        memcpy(value.pwszVal, APP_USER_MODEL_ID, sizeof(WCHAR) * (wcslen(APP_USER_MODEL_ID) + 1));
        result = IPropertyStore_SetValue(property_store, &APP_USER_MODEL_ID_PROPERTY, &value);
    }
    if (SUCCEEDED(result)) {
        result = IPropertyStore_Commit(property_store);
    }
    PropVariantClear(&value);

cleanup:
    if (property_store != NULL) {
        IPropertyStore_Release(property_store);
    }
    if (should_uninitialize) {
        CoUninitialize();
    }
    return SUCCEEDED(result) ? 0 : 1;
}

static int launch_python(int argc, WCHAR **argv) {
    WCHAR *directory = module_directory();
    WCHAR *python_path = NULL;
    WCHAR *command_line = NULL;
    STARTUPINFOW startup;
    PROCESS_INFORMATION process;
    DWORD error_code;

    if (directory == NULL) {
        return 1;
    }
    python_path = join_runtime_python(directory);
    if (python_path == NULL) {
        HeapFree(GetProcessHeap(), 0, directory);
        return 1;
    }
    if (GetFileAttributesW(python_path) == INVALID_FILE_ATTRIBUTES) {
        HeapFree(GetProcessHeap(), 0, python_path);
        HeapFree(GetProcessHeap(), 0, directory);
        return 1;
    }

    command_line = make_python_command_line(python_path, argc, argv);
    if (command_line == NULL) {
        HeapFree(GetProcessHeap(), 0, python_path);
        HeapFree(GetProcessHeap(), 0, directory);
        return 1;
    }

    ZeroMemory(&startup, sizeof(startup));
    startup.cb = sizeof(startup);
    ZeroMemory(&process, sizeof(process));
    if (!CreateProcessW(
            python_path,
            command_line,
            NULL,
            NULL,
            FALSE,
            CREATE_UNICODE_ENVIRONMENT,
            NULL,
            directory,
            &startup,
            &process)) {
        error_code = GetLastError();
        if (error_code != ERROR_FILE_NOT_FOUND && error_code != ERROR_PATH_NOT_FOUND) {
            WCHAR message[160];
            wsprintfW(message, L"Clockwork PDF could not start (Windows error %lu).", error_code);
            MessageBoxW(NULL, message, APP_TITLE, MB_OK | MB_ICONERROR);
        }
        HeapFree(GetProcessHeap(), 0, command_line);
        HeapFree(GetProcessHeap(), 0, python_path);
        HeapFree(GetProcessHeap(), 0, directory);
        return 1;
    }

    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    HeapFree(GetProcessHeap(), 0, command_line);
    HeapFree(GetProcessHeap(), 0, python_path);
    HeapFree(GetProcessHeap(), 0, directory);
    return 0;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR command_line, int show_command) {
    int argc = 0;
    WCHAR **argv;
    int result;
    (void)instance;
    (void)previous;
    (void)command_line;
    (void)show_command;

    SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID);
    argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (argv == NULL) {
        return 1;
    }
    if (argc == 3 && wcscmp(argv[1], SET_SHORTCUT_APP_ID_ARGUMENT) == 0) {
        result = set_shortcut_app_user_model_id(argv[2]);
    } else {
        result = launch_python(argc, argv);
    }
    LocalFree(argv);
    return result;
}
