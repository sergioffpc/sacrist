"""The names that a namespace of a new package cannot have.

A namespace cannot have the name of anything else that is global: a function of
the C library, such as `log`, is enough for a source that includes its header
not to compile. Neither can it be `flush`, which the `<ostream>` of libstdc++
uses without `std::`.
"""

import re

# What is taken by its form: a name without a lowercase letter, as macros have,
# that of a type of POSIX, and those of a few large families of the C library
# and of GoogleTest. The names are too many to list, and some that nobody has
# taken are among them.
FORMS = re.compile(
    r"[^a-z]+"
    r"|(GTEST|M|SYS|pthread|ptrauth)_\w*"
    r"|\w+_t"
    r"|\w+f(32x?|64x?|128)(_[lr])?"
)

# The other ones, in the order of ASCII: the keywords of C++, and what the
# sources of a new package, GoogleTest and Google Benchmark bring with the
# headers that they include, with each standard library, on x86-64 and on arm64.
# `uv run python tools/taken_names.py` lists them. To write them again, put
# together what it prints for the two architectures, with `LC_ALL=C sort -u`.
_TAKEN = """
L_ctermid L_cuserid L_tmpnam P_tmpdir a64l abi abort abs access acct acos acosf
acosh acoshf acoshl acosl acospi acospif acospil adjtime alarm alignas
aligned_alloc alignof alloca and and_eq arc4random arc4random_buf
arc4random_uniform asctime asctime_r asin asinf asinh asinhf asinhl asinl asinpi
asinpif asinpil asm asprintf assert assert_perror at_quick_exit atan atan2
atan2f atan2l atan2pi atan2pif atan2pil atanf atanh atanhf atanhl atanl atanpi
atanpif atanpil atexit atof atoi atol atoll auto basename bcmp bcopy be16toh
be32toh be64toh benchmark bind_textdomain_codeset bindtextdomain bitand bitor
bool break brk bsearch btowc bzero calloc canonicalize canonicalize_file_name
canonicalizef canonicalizel case catch catclose catgets catopen cbrt cbrtf cbrtl
ceil ceilf ceill char chdir chmod chown chroot class clearenv clearerr
clearerr_unlocked clock clock_adjtime clock_getcpuclockid clock_getres
clock_gettime clock_nanosleep clock_settime clone close close_range closefrom
co_await co_return co_yield compl compoundn compoundnf compoundnl concept
confstr const const_cast consteval constexpr constinit continue copy_file_range
copysign copysignf copysignl cos cosf cosh coshf coshl cosl cospi cospif cospil
crypt ctermid ctime ctime_r cuserid daddl daemon daylight dcgettext dcngettext
ddivl decltype default delete dfmal dgettext difftime div dmull dngettext do
double dprintf drand48 drand48_data drand48_r drem dremf dreml dsqrtl dsubl dup
dup2 dup3 duplocale dynamic_cast dysize eaccess ecvt ecvt_r elf_prpsinfo
elf_prstatus elf_siginfo else endusershell enum environ erand48 erand48_r erf
erfc erfcf erfcl erff erfl errno esr_context euidaccess execl execle execlp
execv execve execveat execvp execvpe exit exp exp10 exp10f exp10l exp10m1
exp10m1f exp10m1l exp2 exp2f exp2l exp2m1 exp2m1f exp2m1l expf expl explicit
explicit_bzero expm1 expm1f expm1l export extern extra_context fabs fabsf fabsl
faccessat fadd faddl false fchdir fchmod fchmodat fchown fchownat fclose
fcloseall fcvt fcvt_r fd_mask fd_set fdatasync fdim fdimf fdiml fdiv fdivl
fdopen feof feof_unlocked ferror ferror_unlocked fexecve fflush fflush_unlocked
ffma ffmal ffs ffsl ffsll fgetc fgetc_unlocked fgetpos fgetpos64 fgets
fgets_unlocked fgetwc fgetwc_unlocked fgetws fgetws_unlocked fileno
fileno_unlocked finite finitef finitel float flockfile floor floorf floorl flush
fma fmaf fmal fmax fmaxf fmaximum fmaximum_mag fmaximum_mag_num
fmaximum_mag_numf fmaximum_mag_numl fmaximum_magf fmaximum_magl fmaximum_num
fmaximum_numf fmaximum_numl fmaximumf fmaximuml fmaxl fmaxmag fmaxmagf fmaxmagl
fmemopen fmin fminf fminimum fminimum_mag fminimum_mag_num fminimum_mag_numf
fminimum_mag_numl fminimum_magf fminimum_magl fminimum_num fminimum_numf
fminimum_numl fminimumf fminimuml fminl fminmag fminmagf fminmagl fmod fmodf
fmodl fmul fmull fopen fopen64 fopencookie for fork fpathconf fpclassify
fpmr_context fprintf fpsimd_context fputc fputc_unlocked fputs fputs_unlocked
fputwc fputwc_unlocked fputws fputws_unlocked fread fread_unlocked free
free_aligned_sized free_sized freelocale freopen freopen64 frexp frexpf frexpl
friend fromfp fromfpf fromfpl fromfpx fromfpxf fromfpxl fscanf fseek fseeko
fseeko64 fsetpos fsetpos64 fsqrt fsqrtl fstat fstat64 fstatat fstatat64 fsub
fsubl fsync ftell ftello ftello64 ftruncate ftruncate64 ftrylockfile funlockfile
futimens futimes futimesat fwide fwprintf fwrite fwrite_unlocked fwscanf gamma
gammaf gammal gcs_context gcvt get_current_dir_name getc getc_unlocked getchar
getchar_unlocked getcpu getcwd getdate getdate_err getdate_r getdelim
getdomainname getdtablesize getegid getentropy getenv geteuid getgid getgroups
gethostid gethostname getitimer getline getloadavg getlogin getlogin_r getopt
getpagesize getpass getpayload getpayloadf getpayloadl getpgid getpgrp getpid
getppid getpt getresgid getresuid getsid getsubopt gettext gettid gettimeofday
getuid getumask getusershell getw getwc getwc_unlocked getwchar
getwchar_unlocked getwd gmtime gmtime_r goto grantpt group_member gsignal
htobe16 htobe32 htobe64 htole16 htole32 htole64 hypot hypotf hypotl if ilogb
ilogbf ilogbl index initstate initstate_r inline int isalnum isalnum_l isalpha
isalpha_l isascii isascii_l isatty isblank isblank_l iscanonical iscntrl
iscntrl_l isctype isdigit isdigit_l iseqsig isfinite isgraph isgraph_l isgreater
isgreaterequal isinf isinff isinfl isless islessequal islessgreater islower
islower_l isnan isnanf isnanl isnormal isprint isprint_l ispunct ispunct_l
issignaling isspace isspace_l issubnormal isunordered isupper isupper_l iswalnum
iswalnum_l iswalpha iswalpha_l iswblank iswblank_l iswcntrl iswcntrl_l iswctype
iswctype_l iswdigit iswdigit_l iswgraph iswgraph_l iswlower iswlower_l iswprint
iswprint_l iswpunct iswpunct_l iswspace iswspace_l iswupper iswupper_l iswxdigit
iswxdigit_l isxdigit isxdigit_l iszero itimerspec itimerval j0 j0f j0l j1 j1f
j1l jn jnf jnl jrand48 jrand48_r kill killpg l64a labs lchmod lchown lcong48
lcong48_r lconv ldexp ldexpf ldexpl ldiv le16toh le32toh le64toh lgamma lgamma_r
lgammaf lgammaf_r lgammal lgammal_r link linkat linux llabs lldiv llogb llogbf
llogbl llrint llrintf llrintl llround llroundf llroundl localeconv localtime
localtime_r lockf log log10 log10f log10l log10p1 log10p1f log10p1l log1p log1pf
log1pl log2 log2f log2l log2p1 log2p1f log2p1l logb logbf logbl logf logl logp1
logp1f logp1l long lrand48 lrand48_r lrint lrintf lrintl lround lroundf lroundl
lseek lseek64 lstat lstat64 lutimes malloc math_errhandling mblen mbrlen mbrtowc
mbsinit mbsnrtowcs mbsrtowcs mbstowcs mbtowc memalignment memccpy memchr memcmp
memcpy memfrob memmem memmove mempcpy memrchr memset memset_explicit mkdir
mkdirat mkdtemp mkfifo mkfifoat mknod mknodat mkostemp mkostemp64 mkostemps
mkostemps64 mkstemp mkstemp64 mkstemps mkstemps64 mktemp mktime modf modff modfl
mrand48 mrand48_r mutable namespace nan nanf nanl nanosleep nearbyint nearbyintf
nearbyintl new newlocale nextafter nextafterf nextafterl nextdown nextdownf
nextdownl nexttoward nexttowardf nexttowardl nextup nextupf nextupl ngettext
nice nl_catd nl_item noexcept not not_eq nrand48 nrand48_r nullptr obstack
obstack_printf obstack_vprintf offsetof on_exit open_memstream open_wmemstream
operator optarg opterr optind optopt or or_eq pathconf pause pclose perror pipe
pipe2 poe_context popen posix_memalign posix_openpt pow powf powl pown pownf
pownl powr powrf powrl pread pread64 printf private profil
program_invocation_name program_invocation_short_name protected proto2 pselect
psiginfo psignal ptsname ptsname_r public putc putc_unlocked putchar
putchar_unlocked putenv puts putw putwc putwc_unlocked putwchar
putwchar_unlocked pwrite pwrite64 qecvt qecvt_r qfcvt qfcvt_r qgcvt qsort
qsort_r quick_exit raise rand rand_r random random_data random_r rawmemchr
re_compile_fastmap re_compile_pattern re_match re_match_2 re_pattern_buffer
re_registers re_search re_search_2 re_set_registers re_set_syntax
re_syntax_options read readlink readlinkat realloc reallocarray realpath regcomp
regerror regexec regfree register reinterpret_cast remainder remainderf
remainderl remove remquo remquof remquol rename renameat renameat2 requires
return revoke rewind rindex rint rintf rintl rmdir rootn rootnf rootnl round
roundeven roundevenf roundevenl roundf roundl rpmatch rsqrt rsqrtf rsqrtl rusage
sa_handler sa_sigaction sbrk scalb scalbf scalbl scalbln scalblnf scalblnl
scalbn scalbnf scalbnl scanf sched_attr sched_get_priority_max
sched_get_priority_min sched_getaffinity sched_getattr sched_getcpu
sched_getparam sched_getscheduler sched_param sched_priority
sched_rr_get_interval sched_setaffinity sched_setattr sched_setparam
sched_setscheduler sched_yield secure_getenv seed48 seed48_r select
sem_clockwait sem_close sem_destroy sem_getvalue sem_init sem_open sem_post
sem_timedwait sem_trywait sem_unlink sem_wait setbuf setbuffer setdomainname
setegid setenv seteuid setgid sethostid sethostname setitimer setlinebuf
setlocale setlogin setns setpayload setpayloadf setpayloadl setpayloadsig
setpayloadsigf setpayloadsigl setpgid setpgrp setregid setresgid setresuid
setreuid setsid setstate setstate_r settimeofday setuid setusershell setvbuf
short si_addr si_addr_lsb si_arch si_band si_call_addr si_fd si_int si_lower
si_overrun si_pid si_pkey si_ptr si_status si_stime si_syscall si_timerid si_uid
si_upper si_utime si_value sigabbrev_np sigaction sigaddset sigaltstack
sigandset sigblock sigcontext sigcontext_struct sigdelset sigdescr_np
sigemptyset sigev_notify_attributes sigev_notify_function sigevent sigfillset
siggetmask sighold sigignore siginterrupt sigisemptyset sigismember sigmask
signal signbit signed signgam significand significandf significandl sigorset
sigpause sigpending sigprocmask sigqueue sigrelse sigreturn sigset sigsetmask
sigstack sigsuspend sigtimedwait sigval sigwait sigwaitinfo sin sincos sincosf
sincosl sinf sinh sinhf sinhl sinl sinpi sinpif sinpil sizeof sleep snprintf
sprintf sqrt sqrtf sqrtl srand srand48 srand48_r srandom srandom_r sscanf
ssignal st_atime st_ctime st_mtime stat stat64 static static_assert static_cast
statx statx_timestamp std stderr stdin stdout stpcpy stpncpy strcasecmp
strcasecmp_l strcasestr strcat strchr strchrnul strcmp strcoll strcoll_l strcpy
strcspn strdup strdupa strerror strerror_l strerror_r strerrordesc_np
strerrorname_np strfromd strfromf strfroml strfry strftime strftime_l strlcat
strlcpy strlen strncasecmp strncasecmp_l strncat strncmp strncpy strndup
strndupa strnlen strpbrk strptime strptime_l strrchr strsep strsignal strspn
strstr strtod strtod_l strtof strtof_l strtok strtok_r strtol strtol_l strtold
strtold_l strtoll strtoll_l strtoq strtoul strtoul_l strtoull strtoull_l strtouq
struct strverscmp strxfrm strxfrm_l sve_context sve_vl_from_vq sve_vl_valid
sve_vq_from_vl swab switch swprintf swscanf symlink symlinkat sync syncfs
syscall sysconf system sysv_signal tan tanf tanh tanhf tanhl tanl tanpi tanpif
tanpil tcgetpgrp tcsetpgrp template tempnam testing textdomain tgamma tgammaf
tgammal tgkill this thread_local throw time timegm timelocal timer_create
timer_delete timer_getoverrun timer_gettime timer_settime timeradd timerclear
timercmp timerisset timersub timespec timespec_get timespec_getres timeval timex
timezone tm tmpfile tmpfile64 tmpnam tmpnam_r toascii toascii_l tolower
tolower_l totalorder totalorderf totalorderl totalordermag totalordermagf
totalordermagl toupper toupper_l towctrans towctrans_l towlower towlower_l
towupper towupper_l tpidr2_context true trunc truncate truncate64 truncf truncl
try ttyname ttyname_r ttyslot typedef typeid typename tzname tzset u_char u_int
u_long u_short uabs ualarm ufromfp ufromfpf ufromfpl ufromfpx ufromfpxf
ufromfpxl uint ulabs ullabs ulong umask ungetc ungetwc union unix unlink
unlinkat unlockpt unsetenv unshare unsigned uselocale user_fpsimd_struct
user_regs_struct ushort using usleep utimensat utimes va_arg va_copy va_end
va_list va_start valloc vasprintf vdprintf vfork vfprintf vfscanf vfwprintf
vfwscanf vhangup virtual void volatile vprintf vscanf vsnprintf vsprintf vsscanf
vswprintf vswscanf vwprintf vwscanf wait wait3 wait4 waitid waitpid wcpcpy
wcpncpy wcrtomb wcscasecmp wcscasecmp_l wcscat wcschr wcschrnul wcscmp wcscoll
wcscoll_l wcscpy wcscspn wcsdup wcsftime wcsftime_l wcslcat wcslcpy wcslen
wcsncasecmp wcsncasecmp_l wcsncat wcsncmp wcsncpy wcsnlen wcsnrtombs wcspbrk
wcsrchr wcsrtombs wcsspn wcsstr wcstod wcstod_l wcstof wcstof_l wcstok wcstol
wcstol_l wcstold wcstold_l wcstoll wcstoll_l wcstombs wcstoq wcstoul wcstoul_l
wcstoull wcstoull_l wcstouq wcswcs wcswidth wcsxfrm wcsxfrm_l wctob wctomb
wctrans wctrans_l wctype wctype_l wcwidth while wmemchr wmemcmp wmemcpy wmemmove
wmempcpy wmemset wprintf write wscanf xor xor_eq y0 y0f y0l y1 y1f y1l yn ynf
ynl za_context zt_context
"""


def is_taken(name: str) -> bool:
    """Returns whether something else may have the name of a namespace."""
    return name in _TAKEN.split() or FORMS.fullmatch(name) is not None
