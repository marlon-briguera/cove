from cove.scanner import scan_executable_lines, scan_qnx_only_lines

SAMPLE = """\
#include <stdio.h>

/* header comment */
static void common(void)
{
    puts("both");
}

#ifdef __QNX__
    qnx_ipc_setup();

    /* qnx comment only */
}
#if defined(__QNXNTO__)
    nested_nto();
#else
    not_nto();
#endif
#else
    linux_path();
#endif

int main(void)
{
#if defined(__QNX__)
    return qnx_main();
#else
    return 0;
#endif
}
"""


def test_qnx_only_lines_across_nested_branches() -> None:
    assert scan_qnx_only_lines(SAMPLE) == {10, 15, 26}


def test_executable_lines_exclude_blank_comment_brace_and_directives() -> None:
    assert scan_executable_lines(SAMPLE) == {4, 6, 10, 15, 17, 20, 23, 26, 28}


def test_qnx_only_lines_is_subset_of_executable_lines() -> None:
    assert scan_qnx_only_lines(SAMPLE) <= scan_executable_lines(SAMPLE)


def test_else_of_qnx_branch_is_not_qnx_only() -> None:
    source = """\
#ifdef __QNXNTO__
    on_qnx();
#else
    off_qnx();
#endif
"""
    assert scan_qnx_only_lines(source) == {2}
    assert scan_executable_lines(source) == {2, 4}


def test_negated_qnx_condition_is_not_qnx_only() -> None:
    source = """\
#if !defined(__QNX__)
    linux_only();
#endif
#ifndef __QNXNTO__
    also_linux_only();
#endif
"""
    assert scan_qnx_only_lines(source) == set()
    assert scan_executable_lines(source) == {2, 5}


def test_block_comment_continuation_is_not_executable() -> None:
    source = """\
/* multi
   line
*/
code(); /* trailing comment */
/* one-line */ more_code();
"""
    assert scan_executable_lines(source) == {4, 5}


def test_qnx_branch_inside_else_of_generic_conditional() -> None:
    source = """\
#ifndef HAVE_X
    fallback();
#else
#ifdef __QNX__
    qnx_fallback();
#endif
#endif
"""
    assert scan_qnx_only_lines(source) == {5}


def test_elif_qnx_branch() -> None:
    source = """\
#if defined(A)
    a_branch();
#elif defined(__QNX__)
    qnx_branch();
#else
    other_branch();
#endif
"""
    assert scan_qnx_only_lines(source) == {4}


def test_empty_source_has_no_lines() -> None:
    assert scan_qnx_only_lines("") == set()
    assert scan_executable_lines("") == set()


def test_backslash_continued_directive_joins_lines() -> None:
    source = """\
#if defined(__QNX__) && \\
    defined(__QNXNTO__)
    qnx_only();
#endif
"""
    assert scan_qnx_only_lines(source) == {3}
    assert scan_executable_lines(source) == {3}


def test_unsupported_preprocessor_tokens_make_condition_unknown() -> None:
    source = """\
#if defined(__QNX__) && ~defined(__QNXNTO__)
    maybe();
#endif
#if defined(__QNX__) && '!'
    maybe_again();
#endif
#if defined(__QNX__) && (defined(__QNXNTO__)
    unbalanced();
#endif
"""
    assert scan_qnx_only_lines(source) == set()


def test_comment_markers_inside_literals_are_not_comments() -> None:
    source = """\
puts("/* not a comment");
code_after();
slash('//');
more_code();
"""
    assert scan_executable_lines(source) == {1, 2, 3, 4}


def test_comments_are_replaced_with_whitespace() -> None:
    source = """\
#ifdef/**/__QNX__
    qnx_only();
#endif
"""
    assert scan_qnx_only_lines(source) == {2}


def test_function_prototypes_are_not_executable() -> None:
    source = """\
int helper(void);

static void common(void)
{
    helper();
}
"""
    assert scan_executable_lines(source) == {3, 5}


def test_directive_after_multiline_block_comment() -> None:
    source = """\
#ifdef /* comment
*/ __QNX__
    qnx_only();
#endif
"""
    assert scan_qnx_only_lines(source) == {3}
    assert scan_executable_lines(source) == {3}


def test_comment_only_continuation_line_is_not_code() -> None:
    source = """\
#ifdef __QNX__
    qnx(); \\
    /* comment only */
#endif
"""
    assert scan_qnx_only_lines(source) == {2}
    assert scan_executable_lines(source) == {2}


def test_octal_zero_literal_is_false() -> None:
    source = """\
#if 00
    never();
#elif defined(__QNX__)
    qnx_branch();
#endif
"""
    assert scan_qnx_only_lines(source) == {4}


def test_macro_defined_to_zero_is_not_truthy() -> None:
    source = """\
#if defined(__QNX__) || (defined(FEATURE) && !FEATURE)
    maybe();
#endif
"""
    assert scan_qnx_only_lines(source) == set()


def test_nested_branch_inherits_outer_constraints() -> None:
    source = """\
#ifdef FEATURE
#if defined(A)
    a_branch();
#elif !defined(FEATURE) && defined(__QNX__)
    unreachable();
#endif
#endif
"""
    assert scan_qnx_only_lines(source) == set()


def test_elif_after_opaque_guard_remains_qnx_only() -> None:
    source = """\
#if LEVEL == 1
    level_one();
#elif defined(__QNX__)
    qnx_elif();
#endif
"""
    assert scan_qnx_only_lines(source) == {4}


def test_multiline_function_prototype_is_not_code() -> None:
    source = """\
#ifdef __QNX__
int helper(
    void
);
qnx_call();
#endif
"""
    assert scan_qnx_only_lines(source) == {5}
    assert scan_executable_lines(source) == {5}


def test_function_like_macro_guard_is_unknown() -> None:
    source = """\
#if ENABLED(FEATURE)
    opaque();
#elif defined(__QNX__)
    qnx_elif();
#endif
"""
    assert scan_qnx_only_lines(source) == {4}
    assert scan_executable_lines(source) == {2, 4}


def test_blank_line_inside_trailing_block_comment_is_not_code() -> None:
    source = """\
#ifdef __QNX__
qnx(); /*

*/
next();
#endif
"""
    assert scan_qnx_only_lines(source) == {2, 5}
    assert scan_executable_lines(source) == {2, 5}


def test_prototype_split_after_return_type_is_not_code() -> None:
    source = """\
#ifdef __QNX__
static int
helper(void);
qnx_call();
#endif
"""
    assert scan_qnx_only_lines(source) == {4}
    assert scan_executable_lines(source) == {4}


def test_prototype_split_after_single_identifier_return_type() -> None:
    source = """\
#ifdef __QNX__
int
helper(void);
qnx_call();
#endif
"""
    assert scan_qnx_only_lines(source) == {4}
    assert scan_executable_lines(source) == {4}


def test_elif_after_exhaustive_branches_is_unreachable() -> None:
    source = """\
#if defined(A)
    a_branch();
#elif !defined(A)
    not_a_branch();
#elif defined(__QNX__)
    qnx_branch();
#endif
"""
    assert scan_qnx_only_lines(source) == set()
