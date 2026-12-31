"""The editions: what a preset of `[lints]` turns on in each of them.

An edition fixes the list of a preset. A warning that only a newer Clang
has comes with a new edition, and never changes an old one.
"""

from sacrist import errors

# The preset that turns on nearly every warning of the compiler, as errors.
STRICT = "strict"

# The presets that `preset` in `[lints]` accepts.
PRESETS = (STRICT,)

# The strict list of the edition 2027: every warning group of Clang 21,
# which is what `-Weverything` turns on there, except those that
# `docs/design.md` lists under "Strict preset", each with its reason. The
# names are those of the compiler, without the `-W` of the flag.
#
# A group is named even when a group that holds it is named too, so that
# the list says by itself what is in it.
_STRICT_2027_ON = """
    #pragma-messages #warnings CFString-literal CL4
    IndependentClass-attribute NSObject-attribute aarch64-sme-attributes
    absolute-value abstract-final-class abstract-vbase-init address
    address-of-packed-member address-of-temporary aix-compat
    alias-template-in-declaration-name align-mismatch all alloca
    alloca-with-align-alignof always-inline-coroutine ambiguous-delete
    ambiguous-ellipsis ambiguous-macro ambiguous-member-template
    ambiguous-reversed-operator analyzer-incompatible-plugin
    android-unversioned-fallback anon-enum-enum-conversion
    anonymous-pack-parens apinotes arc arc-bridge-casts-disallowed-in-nonarc
    arc-maybe-repeated-use-of-weak arc-non-pod-memaccess
    arc-performSelector-leaks arc-repeated-use-of-weak arc-retain-cycles
    arc-unsafe-retained-assign argument-outside-range
    argument-undefined-behaviour arm-interrupt-save-fp-no-vfp-unit
    arm-interrupt-vfp-clobber array-bounds array-bounds-pointer-arithmetic
    array-compare array-compare-cxx26 array-parameter asm asm-operand-widths
    assign-enum assume atimport-in-framework-header atomic-access
    atomic-alignment atomic-implicit-seq-cst atomic-memory-ordering
    atomic-properties atomic-property-with-user-defined-accessor
    attribute-packed-for-bitfield attribute-statement attribute-warning
    attributes auto-decl-extensions auto-disable-vptr-sanitizer
    auto-storage-class auto-var-id availability avr-rtlib-linking-quirks
    backend-plugin backslash-newline-escape bad-function-cast binary-literal
    bind-to-temporary-copy bit-int-extension bitfield-constant-conversion
    bitfield-enum-conversion bitfield-width bitwise-conditional-parentheses
    bitwise-instead-of-logical bitwise-op-parentheses
    block-capture-autoreleasing bool-conversion bool-conversions
    bool-operation bounds-safety-counted-by-elt-type-unknown-size
    braced-scalar-init branch-protection bridge-cast
    builtin-assume-aligned-alignment builtin-macro-redefined
    builtin-memcpy-chk-size builtin-requires-header c++0x-compat
    c++0x-extensions c++0x-narrowing c++11-compat
    c++11-compat-deprecated-writable-strings c++11-compat-pedantic
    c++11-compat-reserved-user-defined-literal c++11-extensions
    c++11-extra-semi c++11-inline-namespace c++11-long-long c++11-narrowing
    c++11-narrowing-const-reference c++14-attribute-extensions
    c++14-binary-literal c++14-extensions c++17-attribute-extensions
    c++17-compat c++17-compat-mangling c++17-compat-pedantic
    c++17-extensions c++1y-extensions c++1z-compat c++1z-compat-mangling
    c++1z-extensions c++20-attribute-extensions c++20-compat
    c++20-compat-pedantic c++20-designator c++20-extensions
    c++23-attribute-extensions c++23-extensions c++23-lambda-attributes
    c++26-extensions c++2a-compat c++2a-compat-pedantic c++2a-extensions
    c++2b-extensions c++2c-compat c++2c-extensions c-attribute-extension
    c11-extensions c23-compat c23-extensions c2x-compat c2x-extensions
    c2y-extensions c99-compat c99-designator c99-extensions
    call-to-pure-virtual-from-ctor-dtor called-once-parameter cast-align
    cast-calling-convention cast-function-type cast-function-type-mismatch
    cast-function-type-strict cast-of-sel-type cast-qual cast-qual-unrelated
    cfi-unchecked-callee char-subscripts character-conversion clang-cl-pch
    class-conversion class-varargs cmse-union-leak comma comment comments
    compare-distinct-pointer-types completion-handler complex-component-init
    compound-token-split compound-token-split-by-macro
    compound-token-split-by-space conditional-type-mismatch
    conditional-uninitialized config-macros constant-conversion
    constant-evaluated constant-logical-operand constexpr-not-const consumed
    conversion conversion-null coro-non-aligned-allocation-function
    coro-type-aware-allocation-function coroutine
    coroutine-missing-unhandled-exception covered-switch-default cpp
    cstring-format-directive ctad-maybe-unsupported ctu cuda-compat
    custom-atomic-properties cxx-attribute-extension dangling
    dangling-assignment dangling-assignment-gsl dangling-capture
    dangling-else dangling-field dangling-gsl dangling-initializer-list
    darwin-sdk-settings date-time dealloc-in-category
    debug-compression-unavailable decls-in-multiple-modules
    default-const-init default-const-init-field-unsafe
    default-const-init-unsafe default-const-init-var-unsafe
    defaulted-function-deleted delayed-template-parsing-in-cxx20
    delegating-ctor-cycles delete-abstract-non-virtual-dtor
    delete-incomplete delete-non-abstract-non-virtual-dtor
    delete-non-virtual-dtor delimited-escape-sequence-extension
    deprecate-lax-vec-conv-all deprecated deprecated-altivec-src-compat
    deprecated-anon-enum-enum-conversion deprecated-array-compare
    deprecated-attributes deprecated-builtins deprecated-comma-subscript
    deprecated-copy deprecated-copy-dtor deprecated-copy-with-dtor
    deprecated-copy-with-user-provided-copy
    deprecated-copy-with-user-provided-dtor deprecated-coroutine
    deprecated-declarations deprecated-declarations-switch-case
    deprecated-dynamic-exception-spec deprecated-enum-compare
    deprecated-enum-compare-conditional deprecated-enum-enum-conversion
    deprecated-enum-float-conversion deprecated-implementations
    deprecated-increment-bool deprecated-literal-operator
    deprecated-missing-comma-variadic-parameter deprecated-module-dot-map
    deprecated-non-prototype deprecated-objc-isa-usage
    deprecated-objc-pointer-introspection
    deprecated-objc-pointer-introspection-performSelector
    deprecated-octal-literals deprecated-ofast deprecated-pragma
    deprecated-redundant-constexpr-static-def deprecated-register
    deprecated-this-capture deprecated-type deprecated-volatile
    deprecated-writable-strings direct-ivar-access disabled-macro-expansion
    distributed-object-modifiers div-by-zero division-by-zero
    dll-attribute-on-redeclaration dllexport-explicit-instantiation-decl
    dllimport-static-field-def documentation documentation-deprecated-sync
    documentation-html documentation-pedantic documentation-unknown-command
    dollar-in-identifier-extension double-promotion dtor-name dtor-typedef
    duplicate-decl-specifier duplicate-enum duplicate-method-arg
    duplicate-method-match duplicate-protocol dxil-validation
    dynamic-class-memaccess dynamic-exception-spec
    eager-load-cxx-named-modules effc++ elaborated-enum-base
    elaborated-enum-class embedded-directive empty-body empty-decomposition
    empty-init-stmt empty-translation-unit encode-type endif-labels
    enum-compare enum-compare-conditional enum-compare-switch
    enum-conversion enum-enum-conversion enum-float-conversion
    enum-too-large exceptions excess-initializers excessive-regsave
    exit-time-destructors expansion-to-defined experimental-header-units
    experimental-option explicit-initialize-call explicit-ownership-type
    explicit-specialization-storage-class ext-cxx-type-aware-allocators
    extern-c-compat extern-initializer extra extra-qualification extra-semi
    extra-semi-stmt extra-tokens extractapi-misuse extraneous-template-head
    final-dtor-non-final-class final-macro fixed-point-overflow flag-enum
    flexible-array-extensions float-conversion float-equal
    float-overflow-conversion float-zero-conversion for-loop-analysis format
    format-extra-args format-insufficient-args format-invalid-specifier
    format-non-iso format-nonliteral format-overflow
    format-overflow-non-kprintf format-pedantic format-security
    format-signedness format-truncation format-truncation-non-kprintf
    format-type-confusion format-zero-length format=2 fortify-source
    four-char-constants frame-address framework-include-private-from-public
    free-nonheap-object friend-enum function-def-in-objc-container
    function-effects function-multiversion fuse-ld-path
    future-attribute-extensions gcc-compat global-constructors global-isel
    gnu gnu-alignof-expression gnu-anonymous-struct
    gnu-array-member-paren-init gnu-auto-type gnu-case-range
    gnu-complex-integer gnu-compound-literal-initializer
    gnu-conditional-omitted-operand gnu-designator gnu-empty-struct
    gnu-flexible-array-initializer gnu-flexible-array-union-member
    gnu-folding-constant gnu-imaginary-constant gnu-include-next
    gnu-inline-cpp-without-extern gnu-label-as-value gnu-line-marker
    gnu-null-pointer-arithmetic gnu-pointer-arith gnu-redeclared-enum
    gnu-statement-expression gnu-statement-expression-from-macro-expansion
    gnu-static-float-init gnu-string-literal-operator-template
    gnu-union-cast gnu-variable-sized-type-not-at-end
    gnu-zero-line-directive gnu-zero-variadic-macro-arguments
    gpu-maybe-wrong-side header-guard header-hygiene
    higher-precision-for-complex-division hip-omp-target-directives hip-only
    hlsl-202y-extensions hlsl-availability hlsl-dxc-compatability
    hlsl-extensions hlsl-implicit-binding idiomatic-parentheses
    ignored-attributes ignored-availability-without-sdk-settings
    ignored-base-class-qualifiers ignored-gch ignored-optimization-argument
    ignored-pragma-intrinsic ignored-pragmas ignored-qualifiers
    ignored-reference-qualifiers implicit implicit-atomic-properties
    implicit-const-int-float-conversion
    implicit-conversion-floating-point-to-bool implicit-enum-enum-cast
    implicit-exception-spec-mismatch implicit-fallthrough
    implicit-fallthrough-per-function implicit-fixed-point-conversion
    implicit-float-conversion implicit-function-declaration implicit-int
    implicit-int-conversion implicit-int-conversion-on-negation
    implicit-int-float-conversion implicit-retain-self
    implicitly-unsigned-literal
    import-implementation-partition-unit-in-interface-unit
    import-preprocessor-directive-pedantic inaccessible-base
    include-angled-in-module-purview include-next-absolute-path
    include-next-outside-header incompatible-exception-spec
    incompatible-function-pointer-types
    incompatible-function-pointer-types-strict
    incompatible-library-redeclaration incompatible-ms-pragma-section
    incompatible-ms-struct incompatible-pointer-types
    incompatible-pointer-types-discards-qualifiers
    incompatible-property-type incompatible-sysroot
    incomplete-framework-module-declaration incomplete-implementation
    incomplete-module incomplete-setjmp-declaration incomplete-umbrella
    inconsistent-dllimport inconsistent-missing-destructor-override
    inconsistent-missing-override increment-bool infinite-recursion
    init-priority-reserved initializer-overrides injected-class-name
    inline-asm inline-namespace-reopened-noninline inline-new-delete
    installapi-violation instantiation-after-specialization int-conversion
    int-conversions int-in-bool-context int-to-pointer-cast
    int-to-void-pointer-cast integer-overflow invalid-command-line-argument
    invalid-constexpr invalid-feature-combination invalid-gnu-asm-cast
    invalid-iboutlet invalid-initializer-from-system-header
    invalid-ios-deployment-target invalid-no-builtin-names invalid-noreturn
    invalid-offsetof invalid-or-nonexistent-directory
    invalid-partial-specialization invalid-pp-token invalid-source-encoding
    invalid-specialization invalid-static-assert-message invalid-token-paste
    invalid-unevaluated-string invalid-utf8 invalid-version-availability
    jump-seh-finally keyword-compat keyword-macro knr-promoted-parameter
    language-extension-token legacy-constant-register-binding
    linker-warnings literal-conversion literal-range
    local-type-template-args logical-not-parentheses logical-op-parentheses
    long-long loop-analysis macro-redefined main
    main-attached-to-named-module main-return-type malformed-warning-check
    many-braces-around-scalar-init math-errno-enabled-with-veclib
    mathematical-notation-identifier-extension max-tokens max-unsigned-zero
    memset-transposed-args memsize-comparison method-signatures microsoft
    microsoft-abstract microsoft-anon-tag microsoft-cast microsoft-charize
    microsoft-comment-paste microsoft-const-init microsoft-cpp-macro
    microsoft-default-arg-redefinition microsoft-drectve-section
    microsoft-end-of-file microsoft-enum-forward-reference
    microsoft-enum-value microsoft-exception-spec microsoft-exists
    microsoft-explicit-constructor-call microsoft-extra-qualification
    microsoft-fixed-enum microsoft-flexible-array microsoft-goto
    microsoft-inaccessible-base microsoft-include
    microsoft-init-from-predefined microsoft-inline-on-non-function
    microsoft-mutable-reference microsoft-pure-definition
    microsoft-redeclare-static microsoft-sealed
    microsoft-string-literal-from-predefined microsoft-template
    microsoft-template-shadow microsoft-union-member-reference
    microsoft-unqualified-friend microsoft-using-decl
    microsoft-void-pseudo-dtor misexpect misleading-indentation
    mismatched-new-delete mismatched-parameter-types mismatched-return-types
    mismatched-tags missing-braces missing-constinit missing-declarations
    missing-designated-field-initializers missing-exception-spec
    missing-field-initializers missing-include-dirs
    missing-method-return-type missing-multilib missing-noescape
    missing-noreturn missing-prototype-for-cc missing-prototypes
    missing-selector-name missing-sysroot
    missing-template-arg-list-after-template-kw
    missing-variable-declarations misspelled-assumption mix-packoffset
    module-conflict module-file-config-mismatch module-file-extension
    module-file-mapping-mismatch module-import-in-extern-c
    modules-ambiguous-internal-linkage modules-import-nested-redundant most
    move ms-bitfield-padding msvc-include msvc-not-found multi-gpu multichar
    multilib-not-found multiple-move-vbase nan-infinity-disabled narrowing
    nested-anon-types new-returns-null newline-eof noderef noexcept-type
    non-c-typedef-for-linkage non-gcc non-literal-null-conversion
    non-modular-include-in-framework-module non-modular-include-in-module
    non-pod-varargs non-power-of-two-alignment non-virtual-dtor nonnull
    nonportable-include-path nonportable-private-apinotes-path
    nonportable-private-system-apinotes-path nonportable-sycl
    nonportable-system-include-path nonportable-vector-initialization
    nontrivial-memaccess nontrivial-memcall nrvo nsconsumed-mismatch
    nsreturns-mismatch null-arithmetic null-character null-conversion
    null-dereference null-pointer-arithmetic null-pointer-subtraction
    nullability nullability-completeness nullability-completeness-on-arrays
    nullability-declspec nullability-inferred-on-nested-type
    nullable-to-nonnull-conversion nvcc-compat
    objc-autosynthesis-property-ivar-name-match
    objc-bool-constant-conversion objc-boxing objc-circular-container
    objc-cocoa-api objc-designated-initializers
    objc-dictionary-duplicate-keys objc-duplicate-category-definition
    objc-flexible-array objc-forward-class-redefinition objc-interface-ivars
    objc-literal-compare objc-literal-conversion objc-macro-redefinition
    objc-messaging-id objc-method-access objc-missing-property-synthesis
    objc-missing-super-calls objc-multiple-method-names
    objc-noncopy-retain-block-property objc-nonunified-exceptions
    objc-property-assign-on-object-type objc-property-implementation
    objc-property-implicit-mismatch
    objc-property-matches-cocoa-ownership-rule objc-property-no-attribute
    objc-property-synthesis objc-protocol-method-implementation
    objc-protocol-property-synthesis objc-protocol-qualifiers
    objc-readonly-with-setter-property objc-redundant-api-use
    objc-redundant-literal-use objc-root-class objc-signed-char-bool
    objc-signed-char-bool-implicit-float-conversion
    objc-signed-char-bool-implicit-int-conversion objc-string-compare
    objc-string-concatenation objc-unsafe-perform-selector
    octal-prefix-extension odr old-style-cast openacc
    openacc-cache-var-inside-loop openacc-confusing-routine-name
    openacc-deprecated-clause-alias openacc-self-if-potential-conflict
    opencl-unsupported-rgba openmp openmp-51-extensions openmp-clauses
    openmp-extensions openmp-future openmp-loop-form openmp-mapping
    openmp-target openmp-target-exception option-ignored
    ordered-compare-function-pointers out-of-line-declaration
    out-of-scope-function over-aligned overlength-strings
    overloaded-shift-op-parentheses overloaded-virtual override-init
    override-module overriding-deployment-version overriding-method-mismatch
    overriding-option packed packed-non-pod parentheses parentheses-equality
    partial-availability pass-failed pch-date-time pch-vfs-diff pedantic
    pedantic-core-features pedantic-macros perf-constraint-implies-noexcept
    pessimizing-move pointer-arith pointer-bool-conversion pointer-compare
    pointer-integer-compare pointer-sign pointer-to-enum-cast
    pointer-to-int-cast pointer-type-mismatch poison-system-directories
    potentially-direct-selector potentially-evaluated-expression
    pragma-clang-attribute pragma-once-outside-header pragma-pack
    pragma-pack-suspicious-include pragma-system-header-outside-header
    pragmas pre-c23-compat-pedantic pre-c2x-compat pre-c2x-compat-pedantic
    pre-openmp-51-compat predefined-identifier-outside-function
    preferred-type-bitfield-enum-conversion private-extern private-header
    private-module profile-instr-missing profile-instr-out-of-date
    profile-instr-unprofiled property-access-dot-syntax
    property-attribute-mismatch protocol
    protocol-property-synthesis-ambiguity psabi ptrauth-null-pointers
    qualified-void-return-type quoted-include-in-framework-header
    range-loop-analysis range-loop-bind-reference range-loop-construct
    read-only-types readonly-iboutlet-property receiver-expr
    receiver-forward-class redeclared-class-member
    reduced-bmi-output-overrided redundant-attribute redundant-consteval-if
    redundant-move redundant-parens register reinterpret-base-class reorder
    reorder-ctor reorder-init-list requires-super-attribute
    reserved-attribute-identifier reserved-id-macro reserved-identifier
    reserved-macro-identifier reserved-module-identifier
    reserved-user-defined-literal restrict-expansion
    retained-language-linkage return-local-addr return-mismatch
    return-stack-address return-type return-type-c-linkage rewrite-not-bool
    rtti sarif-format-unstable section selector selector-type-mismatch
    self-assign self-assign-field self-assign-overloaded self-move
    semicolon-before-method-body sentinel sequence-point
    serialized-diagnostics shadow shadow-all shadow-field
    shadow-field-in-constructor shadow-field-in-constructor-modified
    shadow-ivar shadow-uncaptured-local shift-bool shift-count-negative
    shift-count-overflow shift-negative-value shift-op-parentheses
    shift-overflow shift-sign-overflow shorten-64-to-32 sign-compare
    sign-conversion signed-enum-bitfield signed-unsigned-wchar
    single-bit-bitfield-constant-conversion sizeof-array-argument
    sizeof-array-decay sizeof-array-div sizeof-pointer-div
    sizeof-pointer-memaccess slash-u-filename slh-asm-goto
    sometimes-uninitialized source-mgr source-uses-openacc
    source-uses-openmp spir-compat spirv-compat stack-exhausted
    stack-protector static-float-init static-in-inline
    static-inline-explicit-instantiation static-local-in-inline
    static-self-init stdlibcxx-not-found strict-potentially-direct-selector
    strict-primary-template-shadow strict-prototypes strict-selector-match
    string-compare string-concatenation string-conversion string-plus-char
    string-plus-int strlcpy-strlcat-size strncat-size
    suggest-destructor-override suggest-override super-class-method-mismatch
    suspicious-bzero suspicious-memaccess swift-name-attribute switch
    switch-bool switch-enum sync-alignment
    sync-fetch-and-nand-semantics-changed target-clones-mixed-specifiers
    tautological-bitwise-compare tautological-compare
    tautological-constant-compare tautological-constant-in-range-compare
    tautological-constant-out-of-range-compare tautological-negation-compare
    tautological-objc-bool-compare tautological-overlap-compare
    tautological-pointer-compare tautological-type-limit-compare
    tautological-undefined-compare tautological-unsigned-char-zero-compare
    tautological-unsigned-enum-zero-compare
    tautological-unsigned-zero-compare tautological-value-range-compare
    tcb-enforcement template-in-declaration-name tentative-definition-array
    tentative-definition-incomplete-type thread-safety
    thread-safety-analysis thread-safety-attributes thread-safety-beta
    thread-safety-pointer thread-safety-precise
    thread-safety-reference thread-safety-reference-return
    thread-safety-verbose trigraphs type-limits type-safety
    typedef-redefinition typename-missing unable-to-open-stats-file
    unaligned-access unaligned-qualifier-implicit-cast
    unavailable-declarations undeclared-selector undef undef-prefix
    undef-true undefined-arm-za undefined-arm-zt0 undefined-bool-conversion
    undefined-func-template undefined-inline undefined-internal
    undefined-internal-type undefined-reinterpret-cast
    undefined-var-template underaligned-exception-object
    underlying-atomic-qualifier-ignored underlying-cv-qualifier-ignored
    unevaluated-expression unguarded-availability unguarded-availability-new
    unicode unicode-homoglyph unicode-whitespace unicode-zero-width
    uninitialized uninitialized-const-pointer uninitialized-const-reference
    uninitialized-explicit-init unique-object-duplication
    unknown-acc-extension-clause unknown-argument unknown-assumption
    unknown-attributes unknown-cuda-version unknown-directives
    unknown-escape-sequence unknown-pragmas unknown-sanitizers
    unknown-warning-option unnamed-type-template-args
    unnecessary-virtual-specifier unneeded-internal-declaration
    unneeded-member-function unqualified-std-cast-call unreachable-code
    unreachable-code-aggressive unreachable-code-break
    unreachable-code-fallthrough unreachable-code-generic-assoc
    unreachable-code-loop-increment unreachable-code-return
    unsafe-buffer-usage unsafe-buffer-usage-in-container
    unsafe-buffer-usage-in-libc-call unsequenced unsupported-abi
    unsupported-abs unsupported-availability-guard unsupported-cb
    unsupported-dll-base-class-template unsupported-floating-point-opt
    unsupported-friend unsupported-gpopt unsupported-nan
    unsupported-target-opt unsupported-visibility
    unterminated-string-initialization unusable-partial-specialization
    unused unused-but-set-parameter unused-but-set-variable
    unused-command-line-argument unused-comparison unused-const-variable
    unused-exception-parameter unused-function unused-getter-return-value
    unused-label unused-lambda-capture unused-local-typedef
    unused-local-typedefs unused-macros unused-member-function
    unused-parameter unused-private-field unused-property-ivar unused-result
    unused-template unused-value unused-variable unused-volatile-lvalue
    used-but-marked-unused user-defined-literals user-defined-warnings
    varargs variadic-macro-arguments-omitted variadic-macros vec-elem-size
    vector-conversion vector-conversions vexing-parse visibility vla
    vla-cxx-extension vla-extension vla-extension-static-assert
    void-pointer-to-enum-cast void-pointer-to-int-cast void-ptr-dereference
    wasm-exception-spec weak-template-vtables writable-strings
    write-strings xor-used-as-pow zero-as-null-pointer-constant
    zero-length-array
"""

# Left out, but inside a group of the list: switched off after it.
_STRICT_2027_OFF = """
    no-c++98-c++11-compat-binary-literal
    no-c++98-compat-bind-to-temporary-copy no-c++98-compat-extra-semi
    no-c++98-compat-local-type-template-args
    no-c++98-compat-unnamed-type-template-args no-default-const-init-field
    no-default-const-init-var no-nullability-extension no-pre-c++14-compat
    no-pre-c++17-compat no-pre-c++17-compat-pedantic no-pre-c++20-compat
    no-pre-c++20-compat-pedantic no-pre-c++23-compat no-pre-c++26-compat
    no-pre-c23-compat
"""

# In the list, but inside a group that was just switched off: switched on
# again, last. `pre-c23-compat` holds it.
_STRICT_2027_ON_AGAIN = """
    variadic-macro-arguments-omitted
"""

# The strict list of each edition, in the order the compiler gets it: a
# later name wins over an earlier one.
_STRICT = {
    "2027": (
        *_STRICT_2027_ON.split(),
        *_STRICT_2027_OFF.split(),
        *_STRICT_2027_ON_AGAIN.split(),
    ),
}

# The editions that `edition` in `[package]` accepts, oldest first.
EDITIONS = tuple(_STRICT)

# The edition of a package whose manifest does not set one: the first one,
# so that a new edition changes nothing for a package that exists.
DEFAULT = EDITIONS[0]

# The edition that `sacrist new` writes.
NEWEST = EDITIONS[-1]


def check_edition(edition: object) -> str:
    """Checks that the `edition` of a `[package]` table is an edition.

    Args:
        edition: The value in the manifest.

    Returns:
        The edition.

    Raises:
        errors.SacristError: The value is not an edition.
    """
    if not isinstance(edition, str) or edition not in EDITIONS:
        raise errors.SacristError(
            f"edition is {edition!r}, which is not an edition: the "
            f"editions are {_listed(EDITIONS)}"
        )
    return edition


def check_preset(preset: object) -> str:
    """Checks that the `preset` of a `[lints]` table is a preset.

    Args:
        preset: The value in the manifest.

    Returns:
        The preset.

    Raises:
        errors.SacristError: The value is not a preset.
    """
    if not isinstance(preset, str) or preset not in PRESETS:
        raise errors.SacristError(
            f"preset in [lints] is {preset!r}, which is not a preset: the "
            f"presets are {_listed(PRESETS)}"
        )
    return preset


def warnings(preset: str, edition: str) -> tuple[str, ...]:
    """Returns the warnings that a preset turns on in an edition.

    Args:
        preset: One of `PRESETS`.
        edition: One of `EDITIONS`.

    Returns:
        The names of the warnings, without the `-W` of the flag, in the
        order the compiler needs: a name that starts with `no-` switches off
        part of what comes before it.
    """
    return {STRICT: _STRICT}[preset][edition]


def _listed(names: tuple[str, ...]) -> str:
    """Returns names as a user reads a list of them, such as "'a', 'b'"."""
    return ", ".join(repr(name) for name in names)
