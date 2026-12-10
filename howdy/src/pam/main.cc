// close_range() needs _GNU_SOURCE for its declaration (glibc >= 2.34).
#define _GNU_SOURCE

#include <cerrno>
#include <csignal>
#include <cstdlib>

#include <fcntl.h>
#include <glob.h>
#include <grp.h>
#include <libintl.h>
#include <pwd.h>
#include <spawn.h>
#include <stdexcept>
#include <sys/signalfd.h>
#include <sys/stat.h>
#include <sys/syslog.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <syslog.h>
#include <unistd.h>

#include <chrono>
#include <condition_variable>
#include <cstring>
#include <fstream>
#include <functional>
#include <future>
#include <mutex>
#include <string>
#include <tuple>
#include <vector>

#include <INIReader.h>

#include <security/pam_appl.h>
#include <security/pam_ext.h>
#include <security/pam_modules.h>

#include "enter_device.hh"
#include "main.hh"
#include "optional_task.hh"
#include <paths.hh>

const auto DEFAULT_TIMEOUT =
    std::chrono::duration<int, std::chrono::milliseconds::period>(100);
const auto MAX_RETRIES = 5;

#define S(msg) gettext(msg)

/**
 * Inspect the status code returned by the compare process
 * @param  pamh          The handle to interface directly with PAM
 * @param  status        The status code
 * @param  config        INI configuration
 * @param  conv_function The PAM conversation function
 * @return               A PAM return code
 */
auto howdy_error(pam_handle_t *pamh, int status, const INIReader &config,
                 const std::function<int(int, const char *)> &conv_function)
    -> int {
  // If the process has exited
  if (WIFEXITED(status)) {
    // Get the status code returned
    status = WEXITSTATUS(status);

    switch (status) {
    case CompareError::NO_FACE_MODEL:
      pam_syslog(pamh, LOG_NOTICE, "Failure, no face model known");
      break;
    case CompareError::TIMEOUT_REACHED:
      if (config.GetBoolean("core", "timeout_notice", true)) {
        conv_function(PAM_ERROR_MSG, S("Failure, timeout reached"));
      }
      pam_syslog(pamh, LOG_ERR, "Failure, timeout reached");
      break;
    case CompareError::ABORT:
      pam_syslog(pamh, LOG_ERR, "Failure, general abort");
      break;
    case CompareError::TOO_DARK:
      conv_function(PAM_ERROR_MSG, S("Face detection image too dark"));
      pam_syslog(pamh, LOG_ERR, "Failure, image too dark");
      break;
    case CompareError::INVALID_DEVICE:
      pam_syslog(pamh, LOG_ERR,
                 "Failure, not possible to open camera at configured path");
      break;
    default:
      conv_function(
          PAM_ERROR_MSG,
          (std::string(S("Unknown error: ")) + std::to_string(status)).c_str());
      pam_syslog(pamh, LOG_ERR, "Failure, unknown error %d", status);
    }
  } else if (WIFSIGNALED(status)) {
    // We get the signal
    status = WTERMSIG(status);

    pam_syslog(pamh, LOG_ERR, "Child killed by signal %s (%d)",
               strsignal(status), status);
  }

  // As this function is only called for error status codes, signal an error to
  // PAM
  return PAM_AUTH_ERR;
}

/**
 * Format the success message if the status is successful or log the error in
 * the other case
 * @param  pamh          The handle to interface directly with PAM
 * @param  username      Username
 * @param  status        Status code
 * @param  config        INI  configuration
 * @param  conv_function PAM conversation function
 * @return          Returns the conversation function return code
 */
auto howdy_status(pam_handle_t *pamh, char *username, int status,
                  const INIReader &config,
                  const std::function<int(int, const char *)> &conv_function)
    -> int {
  if (status != EXIT_SUCCESS) {
    return howdy_error(pamh, status, config, conv_function);
  }

  if (!config.GetBoolean("core", "no_confirmation", false)) {
    // Construct confirmation text from i18n string
    std::string confirm_text(S("Identified face as {}"));
    std::string identify_msg =
        confirm_text.replace(confirm_text.find("{}"), 2, std::string(username));
    conv_function(PAM_TEXT_INFO, identify_msg.c_str());
  }

  pam_syslog(pamh, LOG_INFO, "Login approved");

  return PAM_SUCCESS;
}

// File descriptor the PAM module passes the open face model on when it runs
// the compare subprocess as an unprivileged user, and the environment
// variable that tells compare to read the model from it instead of a path.
const auto MODEL_FD = 3;
const auto MODEL_FD_ENV = "HOWDY_MODEL_FD";

/**
 * Spawn the compare subprocess as the target user, passing the open face
 * model on MODEL_FD. The module itself stays root; only the child drops
 * privileges, so a root-only model file can still be read without the
 * whole CPython + dlib + OpenCV process running as root.
 * @param  pamh     The handle to interface directly with PAM
 * @param  username The user whose model was opened and who compare runs as
 * @param  model_fd Open file descriptor for the user's face model
 * @param  args     Argument vector for the compare process
 * @param  envp     Environment for the compare process
 * @return          The child pid, or -1 on failure
 */
auto spawn_compare_as_user(pam_handle_t *pamh, const char *username,
                           int model_fd, char *const *args,
                           char *const *envp) -> pid_t {
  // Resolve the user and their groups here, in the parent: getpwnam() and
  // getgrouplist() are not async-signal-safe and must not run in the child
  // between fork() and execve().
  passwd *pw_entry = getpwnam(username);
  if (pw_entry == nullptr) {
    pam_syslog(pamh, LOG_ERR, "Failed to resolve user %s", username);
    return -1;
  }

  int ngroups = 0;
  getgrouplist(username, pw_entry->pw_gid, nullptr, &ngroups);
  std::vector<gid_t> groups(ngroups);
  if (getgrouplist(username, pw_entry->pw_gid, groups.data(), &ngroups) < 0) {
    pam_syslog(pamh, LOG_ERR, "Failed to resolve groups for user %s",
               username);
    return -1;
  }
  groups.resize(ngroups);

  pid_t child_pid = fork();
  if (child_pid < 0) {
    pam_syslog(pamh, LOG_ERR, "Failed to fork the howdy process: %s (%d)",
               strerror(errno), errno);
    return -1;
  }

  if (child_pid == 0) {
    // Child: only async-signal-safe calls from here until execve(), the
    // module runs threads in the parent. Any failure here exits without
    // running compare, never as root.
    if (dup2(model_fd, MODEL_FD) < 0) {
      _exit(1);
    }
    if (model_fd != MODEL_FD) {
      close(model_fd);
    }

    // Send the output of the python subprocess to stderr, as stdout can be
    // a protocol channel of the program using PAM (like polkit-agent-helper-1)
    if (fcntl(STDERR_FILENO, F_GETFD) != -1) {
      dup2(STDERR_FILENO, STDOUT_FILENO);
    } else {
      // Discard the output if the program using PAM has closed stderr
      int devnull = open("/dev/null", O_WRONLY);
      if (devnull >= 0) {
        dup2(devnull, STDOUT_FILENO);
        if (devnull != STDOUT_FILENO) {
          close(devnull);
        }
      }
    }

    if (setgroups(static_cast<int>(groups.size()), groups.data()) != 0) {
      _exit(1);
    }
    if (setgid(pw_entry->pw_gid) != 0) {
      _exit(1);
    }
    if (setuid(pw_entry->pw_uid) != 0) {
      _exit(1);
    }

    // Close every descriptor above the model fd before execve: the PAM
    // host process may hold root-opened files, and none of them may
    // survive into the unprivileged compare process. Descriptors 0/1/2
    // are stdio and MODEL_FD is the model; everything else goes.
    close_range(MODEL_FD + 1, ~0U, 0);

    execve(PYTHON_EXECUTABLE_PATH, args, envp);
    _exit(127);
  }

  return child_pid;
}

/**
 * Check if Howdy should be enabled according to the configuration and the
 * environment. On success the user's face model is left open in model_fd
 * for the caller to pass to the compare subprocess (see HOWDY_MODEL_FD);
 * the caller closes it.
 * @param  pamh     The handle to interface directly with PAM
 * @param  config   INI configuration
 * @param  username Username
 * @param  model_fd Receives the open file descriptor for the face model,
 *                   -1 if no model could be opened
 * @return          Returns PAM_AUTHINFO_UNAVAIL if it shouldn't be enabled,
 * PAM_SUCCESS otherwise
 */
auto check_enabled(pam_handle_t *pamh, const INIReader &config,
                   const char *username, int &model_fd) -> int {
  // Stop executing if Howdy has been disabled in the config
  if (config.GetBoolean("core", "disabled", false)) {
    pam_syslog(pamh, LOG_INFO, "Skipped authentication, Howdy is disabled");
    return PAM_AUTHINFO_UNAVAIL;
  }

  // Stop if we're in a remote shell and configured to exit
  if (config.GetBoolean("core", "abort_if_ssh", true)) {
    if (checkenv("SSH_CONNECTION") || checkenv("SSH_CLIENT") ||
        checkenv("SSH_TTY") || checkenv("SSHD_OPTS")) {
      pam_syslog(pamh, LOG_INFO,
                 "Skipped authentication, SSH session detected");
      return PAM_AUTHINFO_UNAVAIL;
    }
  }

  // Try to detect the laptop lid state and stop if it's closed
  if (config.GetBoolean("core", "abort_if_lid_closed", true)) {
    glob_t glob_result;

    // Get any files containing lid state
    int return_value =
        glob("/proc/acpi/button/lid/*/state", 0, nullptr, &glob_result);

    // GLOB_NOMATCH means there is no lid, which is normal on desktops
    if (return_value != 0 && return_value != GLOB_NOMATCH) {
      pam_syslog(pamh, LOG_ERR, "Failed to read files from glob: %d",
                 return_value);
      if (errno != 0) {
        pam_syslog(pamh, LOG_ERR, "Underlying error: %s (%d)", strerror(errno),
                   errno);
      }
    } else {
      for (size_t i = 0; i < glob_result.gl_pathc; i++) {
        std::ifstream file(std::string(glob_result.gl_pathv[i]));
        std::string lid_state;
        std::getline(file, lid_state, static_cast<char>(file.eof()));

        if (lid_state.find("closed") != std::string::npos) {
          globfree(&glob_result);

          pam_syslog(pamh, LOG_INFO,
                     "Skipped authentication, closed lid detected");
          return PAM_AUTHINFO_UNAVAIL;
        }
      }
    }
    globfree(&glob_result);
  }

  // Open the face model here and hand the descriptor to the caller: the
  // compare subprocess runs as the target user and cannot re-open a
  // root-only model file, so it reads the model from this descriptor
  // instead (see HOWDY_MODEL_FD). Opening first and fstat()ing closes the
  // stat() -> open() window in which the path could be swapped.
  auto model_path = std::string(USER_MODELS_DIR) + "/" + username + ".dat";
  model_fd = open(model_path.c_str(), O_RDONLY | O_CLOEXEC);
  if (model_fd < 0) {
    return PAM_AUTHINFO_UNAVAIL;
  }

  // Keep the model descriptor above the standard descriptors: the spawn
  // path tests whether stderr is open with fcntl(), and a model opened as
  // descriptor 2 would fake a closed stderr as open.
  if (model_fd <= STDERR_FILENO) {
    int safe_fd = fcntl(model_fd, F_DUPFD, STDERR_FILENO + 1);
    if (safe_fd < 0) {
      close(model_fd);
      model_fd = -1;
      return PAM_AUTHINFO_UNAVAIL;
    }
    close(model_fd);
    model_fd = safe_fd;
  }

  struct stat stat_;
  if (fstat(model_fd, &stat_) != 0 || !S_ISREG(stat_.st_mode)) {
    close(model_fd);
    model_fd = -1;
    return PAM_AUTHINFO_UNAVAIL;
  }

  return PAM_SUCCESS;
}

/**
 * Get the workaround to use for this PAM service. A workaround= module option
 * overrides the value in the config file.
 * @param  pamh   The handle to interface directly with PAM
 * @param  config INI configuration
 * @param  argc   Amount of options in the PAM config
 * @param  argv   Options defined in the PAM config
 * @return        The workaround to use
 */
auto get_service_workaround(pam_handle_t *pamh, const INIReader &config,
                            int argc, const char **argv) -> Workaround {
  const std::string config_workaround =
      config.GetString("core", "workaround", "off");
  auto parsed_workaround = get_workaround(config_workaround);
  if (!parsed_workaround) {
    pam_syslog(pamh, LOG_WARNING, "Unknown workaround in config: %s",
               config_workaround.c_str());
  }
  Workaround workaround = parsed_workaround.value_or(Workaround::Off);

  const std::string workaround_opt = "workaround=";
  for (int i = 0; i < argc; i++) {
    const std::string arg(argv[i]);
    if (arg.rfind(workaround_opt, 0) != 0) {
      continue;
    }

    const std::string value = arg.substr(workaround_opt.size());
    if (auto parsed = get_workaround(value)) {
      workaround = *parsed;
    } else {
      pam_syslog(pamh, LOG_WARNING, "Ignoring unknown workaround option: %s",
                 value.c_str());
    }
  }

  return workaround;
}

/**
 * Start the compare subprocess, dropping to the target user when the module
 * runs as root and passing the open face model on a descriptor; in an
 * unprivileged PAM stack compare runs in the current user context exactly
 * as before and reads the model by path. Consumes (closes) model_fd and
 * destroys file_actions on either path.
 * @param  pamh         The handle to interface directly with PAM
 * @param  username     The user compare runs as when dropping privileges
 * @param  model_fd     Open file descriptor for the user's face model
 * @param  args         Argument vector for the compare process
 * @param  envp         Environment for the compare process
 * @param  file_actions Spawn file actions for the unprivileged path
 * @return              The child pid, or -1 on failure
 */
auto start_compare_process(pam_handle_t *pamh, const char *username,
                           int model_fd, char *const *args,
                           char *const *envp,
                           posix_spawn_file_actions_t *file_actions) -> pid_t {
  pid_t child_pid = -1;

  // The compare subprocess only needs the video device and the user's own
  // face model, so when the module runs as root it drops to the target
  // user before executing compare and passes the open model on a file
  // descriptor. In an unprivileged PAM stack there is nothing to drop
  // from, so compare runs in the current user context exactly as before.
  if (geteuid() == 0) {
    posix_spawn_file_actions_destroy(file_actions);
    child_pid = spawn_compare_as_user(pamh, username, model_fd, args, envp);
    close(model_fd);
    if (child_pid < 0) {
      return -1;
    }
  } else {
    // No privilege to drop and no descriptor to pass: close the model
    // again, compare reads it by path in the current user context.
    close(model_fd);

    // Start the python subprocess
    int spawn_res =
        posix_spawnp(&child_pid, PYTHON_EXECUTABLE_PATH, file_actions,
                     nullptr, args, envp);
    posix_spawn_file_actions_destroy(file_actions);

    // posix_spawnp returns the error code instead of setting errno
    if (spawn_res != 0) {
      pam_syslog(pamh, LOG_ERR, "Can't spawn the howdy process: %s (%d)",
                 strerror(spawn_res), spawn_res);
      return -1;
    }
  }

  return child_pid;
}

/**
 * The main function, runs the identification and authentication
 * @param  pamh     The handle to interface directly with PAM
 * @param  flags    Flags passed on to us by PAM, XORed
 * @param  argc     Amount of options in the PAM config
 * @param  argv     Options defined in the PAM config
 * @param  ask_auth_tok True if we should ask for a password too
 * @return          Returns a PAM return code
 */
auto identify(pam_handle_t *pamh, int flags, int argc, const char **argv,
              bool ask_auth_tok) -> int {
  INIReader config(CONFIG_FILE_PATH);

  // Error out if we could not read the config file
  if (config.ParseError() != 0) {
    pam_syslog(pamh, LOG_ERR, "Failed to parse the configuration file: %d",
               config.ParseError());
    return PAM_SYSTEM_ERR;
  }

  // Will contain the responses from PAM functions
  int pam_res = PAM_IGNORE;

  // Get the username from PAM, needed to match correct face model
  char *username = nullptr;
  pam_res = pam_get_user(pamh, const_cast<const char **>(&username), nullptr);
  if (pam_res != PAM_SUCCESS) {
    pam_syslog(pamh, LOG_ERR, "Failed to get username");
    return pam_res;
  }

  // Check if we should continue, opening the face model on the way: the
  // descriptor is passed to the compare subprocess (see HOWDY_MODEL_FD)
  int model_fd = -1;
  pam_res = check_enabled(pamh, config, username, model_fd);
  if (pam_res != PAM_SUCCESS) {
    return pam_res;
  }

  Workaround workaround = get_service_workaround(pamh, config, argc, argv);

  // Will contain PAM conversation structure
  struct pam_conv *conv = nullptr;
  const void **conv_ptr =
      const_cast<const void **>(reinterpret_cast<void **>(&conv));

  // Retrieve the PAM conversation structure
  pam_res = pam_get_item(pamh, PAM_CONV, conv_ptr);
  if (pam_res != PAM_SUCCESS) {
    pam_syslog(pamh, LOG_ERR, "Failed to acquire conversation");
    return pam_res;
  }

  // Wrap the PAM conversation function in our own, easier function
  auto conv_function = [conv](int msg_type, const char *msg_str) -> int {
    const struct pam_message msg = {.msg_style = msg_type, .msg = msg_str};
    const struct pam_message *msgp = &msg;

    struct pam_response res = {};
    struct pam_response *resp = &res;

    return conv->conv(1, &msgp, &resp, conv->appdata_ptr);
  };

  // Initialize gettext
  setlocale(LC_ALL, "");
  bindtextdomain(GETTEXT_PACKAGE, LOCALEDIR);
  textdomain(GETTEXT_PACKAGE);

  if (config.GetBoolean("core", "detection_notice", false)) {
    if ((conv_function(PAM_TEXT_INFO, S("Attempting facial authentication"))) !=
        PAM_SUCCESS) {
      pam_syslog(pamh, LOG_ERR, "Failed to send detection notice");
    }
  }

  const char *const args[] = {PYTHON_EXECUTABLE_PATH, // NOLINT
                              COMPARE_PROCESS_PATH, username, nullptr};
  pid_t child_pid;

  // Send the output of the python subprocess to stderr, as stdout can be a
  // protocol channel of the program using PAM (like polkit-agent-helper-1)
  posix_spawn_file_actions_t file_actions;
  posix_spawn_file_actions_init(&file_actions);

  if (fcntl(STDERR_FILENO, F_GETFD) != -1) {
    posix_spawn_file_actions_adddup2(&file_actions, STDERR_FILENO,
                                     STDOUT_FILENO);
  } else {
    // Discard the output if the program using PAM has closed stderr
    posix_spawn_file_actions_addopen(&file_actions, STDOUT_FILENO, "/dev/null",
                                     O_WRONLY, 0);
  }

  // Only pass the variables needed to show the auth UI, as the rest of the
  // environment can't be trusted
  std::vector<std::string> env_vars;
  for (const char *name :
       {"DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR"}) {
    const char *value = getenv_value(name);
    if (value != nullptr) {
      env_vars.emplace_back(std::string(name) + "=" + value);
    }
  }

  // Pass the locale so gettext in the subprocess and the auth UI can translate
  for (const char *name : {"LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"}) {
    const char *value = getenv_value(name);
    if (value != nullptr && is_safe_locale(value)) {
      env_vars.emplace_back(std::string(name) + "=" + value);
    }
  }

  // Tell compare to read the face model from the descriptor the module
  // passes it instead of re-opening the model file, but only when the
  // module runs as root and drops to the target user (see below)
  if (geteuid() == 0) {
    env_vars.emplace_back(std::string(MODEL_FD_ENV) + "=" +
                          std::to_string(MODEL_FD));
  }

  // Build the null terminated array posix_spawnp expects
  std::vector<char *> envp;
  envp.reserve(env_vars.size() + 1);
  for (auto &env_var : env_vars) {
    envp.push_back(env_var.data());
  }
  envp.push_back(nullptr);

  // Start compare, dropping to the target user when the module runs as
  // root (see start_compare_process); the model descriptor is consumed.
  child_pid = start_compare_process(pamh, username, model_fd,
                                    const_cast<char *const *>(args),
                                    envp.data(), &file_actions);
  model_fd = -1;
  if (child_pid < 0) {
    return PAM_SYSTEM_ERR;
  }

  // NOTE: We should replace mutex and condition_variable by atomic wait, but
  // it's too recent (C++20)
  std::mutex mutx;
  std::condition_variable convar;
  ConfirmationType confirmation_type(ConfirmationType::Unset);

  // This task wait for the status of the python subprocess (we don't want a
  // zombie process)
  optional_task<int> child_task([&]() -> int {
    int status;
    waitpid(child_pid, &status, 0);
    {
      std::unique_lock<std::mutex> lock(mutx);
      if (confirmation_type == ConfirmationType::Unset) {
        confirmation_type = ConfirmationType::Howdy;
      }
    }
    convar.notify_one();

    return status;
  });
  child_task.activate();

  // This task waits for the password input (if the workaround wants it)
  optional_task<std::tuple<int, char *>> pass_task(
      [&]() -> std::tuple<int, char *> {
    char *auth_tok_ptr = nullptr;
    int pam_res = pam_get_authtok(
        pamh, PAM_AUTHTOK, const_cast<const char **>(&auth_tok_ptr), nullptr);
    {
      std::unique_lock<std::mutex> lock(mutx);
      if (confirmation_type == ConfirmationType::Unset) {
        confirmation_type = ConfirmationType::Pam;
      }
    }
    convar.notify_one();

    return {pam_res, auth_tok_ptr};
  });

  auto ask_pass = ask_auth_tok && workaround != Workaround::Off;

  // We ask for the password if the function requires it and if a workaround is
  // set
  if (ask_pass) {
    pass_task.activate();
  }

  // Wait for the end either of the child or the password input
  {
    std::unique_lock<std::mutex> lock(mutx);
    convar.wait(lock, [&]() -> bool {
      return confirmation_type != ConfirmationType::Unset;
    });
  }

  // The password has been entered or an error has occurred
  if (confirmation_type == ConfirmationType::Pam) {
    // We kill the child because we don't need its result
    kill(child_pid, SIGTERM);
    child_task.stop();

    // We just wait for the thread to stop since it's this one which sent us the
    // confirmation type
    pass_task.stop();

    char *password = nullptr;
    std::tie(pam_res, password) = pass_task.get();

    if (pam_res != PAM_SUCCESS) {
      return pam_res;
    }

    // The password has been entered, we are passing it to PAM stack
    return PAM_IGNORE;
  }

  // The compare process has finished its execution
  child_task.stop();

  // Get python process status code
  int status = child_task.get();

  // If python process ran into a timeout
  // Do not send enter presses or terminate the PAM function, as the user might
  // still be typing their password
  if (WIFEXITED(status) && WEXITSTATUS(status) != EXIT_SUCCESS && ask_pass) {
    // Wait for the password to be typed
    pass_task.stop();

    char *password = nullptr;
    std::tie(pam_res, password) = pass_task.get();

    if (pam_res != PAM_SUCCESS) {
      return howdy_status(pamh, username, status, config, conv_function);
    }

    // The password has been entered, we are passing it to PAM stack
    return PAM_IGNORE;
  }

  // We want to stop the password prompt by emulating an "Enter" input

  if (workaround == Workaround::Input) {
    // We check if we have the right permissions on /dev/uinput
    if (euidaccess("/dev/uinput", W_OK | R_OK) != 0) {
      pam_syslog(pamh, LOG_WARNING,
                 "Insufficient permissions to create the fake device");
      conv_function(PAM_ERROR_MSG,
                    S("Insufficient permissions to send Enter "
                      "press, waiting for user to press it instead"));
    } else {
      try {
        EnterDevice enter_device;
        int retries;

        // We try to send it
        enter_device.send_enter_press();

        for (retries = 0;
             retries < MAX_RETRIES &&
             pass_task.wait(DEFAULT_TIMEOUT) == std::future_status::timeout;
             retries++) {
          enter_device.send_enter_press();
        }

        if (retries == MAX_RETRIES) {
          pam_syslog(pamh, LOG_WARNING,
                     "Failed to send enter input before the retries limit");
          conv_function(PAM_ERROR_MSG, S("Failed to send Enter press, waiting "
                                         "for user to press it instead"));
        }
      } catch (std::runtime_error &err) {
        pam_syslog(pamh, LOG_WARNING, "Failed to send enter input: %s",
                   err.what());
        conv_function(PAM_ERROR_MSG, S("Failed to send Enter press, waiting "
                                       "for user to press it instead"));
      }
    }

    // We stop the thread (will block until the enter key is pressed if the
    // input wasn't focused or if the uinput device failed to send keypress)
    pass_task.stop();
  }

  return howdy_status(pamh, username, status, config, conv_function);
}

// Called by PAM when a user needs to be authenticated, for example by running
// the sudo command
PAM_EXTERN auto pam_sm_authenticate(pam_handle_t *pamh, int flags, int argc,
                                    const char **argv) -> int {
  return identify(pamh, flags, argc, argv, true);
}

// Called by PAM when a session is started, such as by the su command
PAM_EXTERN auto pam_sm_open_session(pam_handle_t *pamh, int flags, int argc,
                                    const char **argv) -> int {
  return identify(pamh, flags, argc, argv, false);
}

// The functions below are required by PAM, but not needed in this module
PAM_EXTERN auto pam_sm_acct_mgmt(pam_handle_t *pamh, int flags, int argc,
                                 const char **argv) -> int {
  return PAM_IGNORE;
}
PAM_EXTERN auto pam_sm_close_session(pam_handle_t *pamh, int flags, int argc,
                                     const char **argv) -> int {
  return PAM_IGNORE;
}
PAM_EXTERN auto pam_sm_chauthtok(pam_handle_t *pamh, int flags, int argc,
                                 const char **argv) -> int {
  return PAM_IGNORE;
}
PAM_EXTERN auto pam_sm_setcred(pam_handle_t *pamh, int flags, int argc,
                               const char **argv) -> int {
  return PAM_IGNORE;
}
