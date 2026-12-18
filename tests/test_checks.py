"""Checks before saving: the sentence about a Python error names the cause only when the cause can be shown,
and the warnings on valid text state what the code does with the edit."""
import sys
import time
import unittest
import warnings

from codemap import checks

NUMBER = "Číslo se v kódu píše bez mezer a bez čárky: %s (pro čitelnost lze %s). Desetinná část se odděluje tečkou."
TWO_ITEMS = " Pokud jde o dvě položky, patří mezi ně čárka."
THOUSANDS = "Zápis %s čte kód jako dvě čísla. Číslo se píše bez čárky: %s. Desetinná část se odděluje tečkou."
DECIMAL = "Zápis %s čte kód jako dvě čísla. Desetinná část čísla se odděluje tečkou: %s."
GENERIC = "Neplatný zápis. Zkontrolujte závorky, uvozovky, čárky a dvojtečky."
NEW_MESSAGES = sys.version_info >= (3, 10)      # older Python says "invalid syntax" to most errors

NESTED = '''class Limits:
    """Limits of one contract."""

    def check(self, amount):
        if amount > 20 000:
            return "over"
        return "ok"
'''


def one(text: str) -> dict:
    found = checks.check_python(text)
    assert len(found) == 1, found
    return found[0]


class NumberRules(unittest.TestCase):
    def test_space_inside_a_number(self):
        found = one("if amount > 20 000:\n    x = 1\n")
        self.assertEqual(found["message"], NUMBER % ("20000", "20_000"))
        self.assertEqual((found["line"], found["column"], found["severity"]), (1, 13, "error"))
        self.assertIn("invalid syntax", found["detail"])            # the words of Python stay available

    def test_space_inside_a_number_names_the_number(self):
        self.assertEqual(one("LIMIT = 1 000 000\n")["message"], NUMBER % ("1000000", "1_000_000"))
        self.assertEqual(one("def f(x):\n    return x * 1 500\n")["message"], NUMBER % ("1500", "1_500"))
        self.assertEqual(one("LIMIT = 20 050\n")["message"], NUMBER % ("20050", "20_050"))      # "leading zeros"
        self.assertEqual(one("LIMIT = 20\u00a0000\n")["message"], NUMBER % ("20000", "20_000"))  # pasted from Excel

    def test_space_inside_a_number_among_items(self):
        """In a list the same writing can be two items: the sentence says both."""
        self.assertEqual(one("x = f(a, 20 000)\n")["message"], NUMBER % ("20000", "20_000") + TWO_ITEMS)
        self.assertEqual(one("x = [1 200, 5]\n")["message"], NUMBER % ("1200", "1_200") + TWO_ITEMS)

    def test_number_inside_nested_code_keeps_line_and_column(self):
        found = one(NESTED)
        self.assertEqual(found["message"], NUMBER % ("20000", "20_000"))
        self.assertEqual((found["line"], found["column"]), (5, 21))
        self.assertEqual(NESTED.split("\n")[4][found["column"] - 1:][:6], "20 000")

    def test_number_on_a_continuation_line(self):
        found = one("x = f(1,\n      date(2 026, 12, 16), 24.3)\n")
        self.assertEqual(found["message"], NUMBER % ("2026", "2_026") + TWO_ITEMS)
        self.assertEqual((found["line"], found["column"]), (2, 12))

    def test_comma_inside_a_number(self):
        found = one("ok = any(v > 20,000 for v in vals)\n")
        self.assertEqual(found["detail"], "Generator expression must be parenthesized")
        self.assertEqual(found["message"], THOUSANDS % ("20,000", "20000"))
        self.assertEqual((found["line"], found["column"]), (1, 14))
        found = one("x = f(limit=20,000)\n")
        self.assertEqual(found["detail"], "positional argument follows keyword argument")
        self.assertEqual(found["message"], THOUSANDS % ("20,000", "20000"))
        self.assertEqual(found["column"], 13)
        self.assertEqual(one("if amount > 20,000:\n    x = 1\n")["message"], THOUSANDS % ("20,000", "20000"))
        self.assertEqual(one("d = date(2,026, 12, 16)\n")["message"], THOUSANDS % ("2,026", "2026"))

    def test_decimal_comma(self):
        self.assertEqual(one("RATE = 0,05\n")["message"], DECIMAL % ("0,05", "0.05"))
        self.assertEqual(one("x = f(rate=0,5)\n")["message"], DECIMAL % ("0,5", "0.5"))
        self.assertEqual(one("t = sum(v * 1,05 for v in vals)\n")["message"], DECIMAL % ("1,05", "1.05"))
        found = one('C = {\n    "tolerance": 0,001,\n}\n')
        self.assertEqual(found["message"], DECIMAL % ("0,001", "0.001"))
        self.assertEqual((found["line"], found["column"]), (2, 18))

    def test_two_causes_on_one_line(self):
        self.assertEqual(one("x = f(20 000, 30 000)\n")["message"], NUMBER % ("20000", "20_000") + TWO_ITEMS)
        self.assertEqual(one("if amount > 20 000\n    pass\n")["message"], NUMBER % ("20000", "20_000"))

    def test_number_rules_do_not_fire_on_other_errors(self):
        self.assertEqual(checks.check_python("f(1, 000)\n"), [])                 # valid: two arguments
        self.assertEqual(checks.check_python("x = (1,2)\ny = [1,000]\n"), [])
        for text in ("f(a=1, 2)\n",                      # a real argument out of order
                     "f(a=20, 000)\n",                   # with a space it is not the writing of one number
                     "f(x for x in y, 1)\n",             # a real generator among arguments
                     'print("20 000" if)\n',             # the number is inside a text
                     'x = "20,000" 5 5\n',
                     "x = [1,2,3 4 5]\n",
                     "x = 10 20\n",                       # not groups of three digits
                     "y = 0,5x\n"):
            message = one(text)["message"]
            self.assertNotIn("Číslo se v kódu píše", message, text)
            self.assertNotIn("čte kód jako", message, text)
        self.assertEqual(one("f(a=1, 2)\n")["message"], checks.python_message("positional argument follows keyword "
                                                                             "argument"))


class CommaRule(unittest.TestCase):
    def test_two_texts_next_to_each_other(self):
        found = one('C = {"Canada": "CA" "Germany": "GE"}\n')
        self.assertEqual(found["message"], "Mezi „CA“ a „Germany“ chybí čárka.")
        self.assertEqual((found["line"], found["column"]), (1, 20))

    def test_text_and_name_or_number(self):
        self.assertEqual(one('x = ["a" name]\n')["message"], "Mezi „a“ a name chybí čárka.")
        self.assertEqual(one('x = [name "b"]\n')["message"], "Mezi name a „b“ chybí čárka.")
        self.assertEqual(one('C = {"a": 1 "b": 2}\n')["message"], "Mezi 1 a „b“ chybí čárka.")
        self.assertEqual(one('x = f("a" "b" c)\n')["message"], "Mezi „b“ a c chybí čárka.")
        self.assertEqual(one('C = {"a": [1, 2] "b": [3]}\n')["message"], "Mezi ] a „b“ chybí čárka.")

    def test_missing_comma_at_the_end_of_a_line(self):
        found = one('C = {\n    "a": 1\n    "b": 2,\n}\n')
        self.assertEqual(found["message"], "Na konci řádku 2 chybí čárka (mezi 1 a „b“).")
        self.assertEqual((found["line"], found["column"]), (2, 11))
        found = one('C = {\n    "a": "x"\n    "b": "y",\n}\n')
        self.assertEqual(found["message"], "Na konci řádku 2 chybí čárka (mezi „x“ a „b“).")

    def test_neighbours_are_shortened(self):
        long_text = "a" * 50
        message = one('x = ["%s" name]\n' % long_text)["message"]
        self.assertEqual(message, "Mezi „%s…“ a name chybí čárka." % ("a" * 29))

    def test_key_without_colon(self):
        self.assertEqual(one('d = {"a": 2, "b" 1}\n')["message"], "Mezi „b“ a 1 chybí dvojtečka.")
        self.assertEqual(one('d = {"a" 1}\n')["message"], "Mezi „a“ a 1 chybí čárka nebo dvojtečka.")

    def test_texts_joined_on_purpose_are_valid(self):
        self.assertEqual(checks.check_python('x = ["a" "b", "c"]\nm = ("one "\n     "two")\n'), [])

    def test_joined_texts_are_not_blamed_for_another_error(self):
        """Two texts in a row are valid Python: they are named only when a comma between them removes the error."""
        message = one('x = ["a" "b", c d]\n')["message"]
        self.assertNotIn("„a“ a „b“", message)
        message = one('x = ["a" "b", 1 +]\n')["message"]
        self.assertNotIn("chybí čárka", message)

    def test_two_names_are_not_called_a_missing_comma(self):
        message = one("total = (price quantity)\n")["message"]
        self.assertNotIn("Mezi price", message)
        if NEW_MESSAGES:
            self.assertEqual(message, checks.python_message("invalid syntax. Perhaps you forgot a comma?"))

    def test_missing_closing_quote_is_not_called_a_missing_comma(self):
        text = 'x = f(a,\n      "one "\n      "two)\n'
        found = one(text)
        self.assertEqual(found["message"], "Text v uvozovkách není na řádku ukončený.")
        self.assertEqual(found["line"], 3)


class ColonRule(unittest.TestCase):
    def test_every_block_word(self):
        cases = {"if": "if x > 5\n    y = 1\n", "else": "if x:\n    y = 1\nelse\n    y = 2\n",
                 "elif": "if x:\n    pass\nelif y\n    pass\n", "for": "for a in b\n    pass\n",
                 "while": "while True\n    pass\n", "def": "def f(a)\n    return a\n", "class": "class A\n    pass\n",
                 "try": "try\n    pass\nexcept Exception:\n    pass\n",
                 "except": "try:\n    pass\nexcept Exception\n    pass\n", "with": "with open(a) as f\n    pass\n",
                 "finally": "try:\n    pass\nfinally\n    pass\n"}
        for word, text in cases.items():
            found = one(text)
            self.assertEqual(found["message"], "Na konci řádku s „%s“ chybí dvojtečka." % word, text)
            line = text.split("\n")[found["line"] - 1]
            self.assertTrue(line.startswith(word), text)
            self.assertEqual(found["column"], len(line) + 1, text)        # where the colon belongs

    def test_colon_before_a_comment_and_in_nested_code(self):
        found = one("if x > 5  # note\n    y = 1\n")
        self.assertEqual((found["message"], found["column"]), ("Na konci řádku s „if“ chybí dvojtečka.", 9))
        found = one("class A:\n    def f(self):\n        for item in self.items\n            pass\n")
        self.assertEqual(found["message"], "Na konci řádku s „for“ chybí dvojtečka.")
        self.assertEqual((found["line"], found["column"]), (3, 31))

    def test_header_over_more_lines(self):
        found = one("def f(a,\n      b)\n    return a\n")
        self.assertEqual(found["message"], "Na konci řádku chybí dvojtečka (zápis začíná slovem „def“ na řádku 1).")
        self.assertEqual((found["line"], found["column"]), (2, 9))

    def test_no_colon_sentence_when_the_colon_is_there(self):
        self.assertNotIn("chybí dvojtečka", one("if x > 5 y:\n    pass\n")["message"])
        self.assertNotIn("chybí dvojtečka", one("if x: y = 1 2\n")["message"])
        self.assertEqual(checks.check_python("if x: y = 1\n"), [])


class OtherCauses(unittest.TestCase):
    def test_single_equals_in_a_condition(self):
        sentence = "V podmínce se porovnává dvěma znaky ==; jeden znak = ukládá hodnotu."
        found = one("if x = 5:\n    pass\n")
        self.assertEqual((found["message"], found["column"]), (sentence, 6))
        self.assertEqual(one('while name = "a":\n    pass\n')["message"], sentence)
        valid = "if x == 5 and (y := 3) and f(a=1) and x <= 2 and x != 3:\n    pass\n"
        self.assertEqual(checks.check_python(valid), [])

    def test_assignment_to_a_value(self):
        message = one("5 = x\n")["message"]
        self.assertTrue(message.startswith("Vlevo od znaku = musí být název, do kterého se hodnota ukládá."))

    def test_brackets_and_quotes_keep_their_sentences(self):
        self.assertEqual(one("x = f(1, 2\ny = 3\n")["message"], "Závorka ( není uzavřená.")
        self.assertEqual(one("x = [1, 2\ny = 3\n")["line"], 1)
        self.assertEqual(one("x = f(1))\n")["message"], "Závorka ) nemá otevírací protějšek.")
        self.assertEqual(one("x = f(1]\n")["message"], "Závorka ] neodpovídá otevírací závorce (.")
        self.assertEqual(one('x = "abc\ny = 1\n')["message"], "Text v uvozovkách není na řádku ukončený.")
        self.assertEqual(one('x = """abc\ny = 1\n')["message"], "Text ve trojitých uvozovkách není ukončený.")

    def test_unclosed_bracket_is_not_claimed_when_a_closing_one_is_left_over(self):
        self.assertNotEqual(one("x = [\n    a\n    b,\n]\n")["message"], "Závorka [ není uzavřená.")

    def test_else_without_if(self):
        found = one("x = 1\nelse:\n    pass\n")
        self.assertEqual(found["message"], "Řádek začíná slovem „else“, ale nad ním není „if“ (nebo „for“, „while“, "
                                           "„try“) se stejným odsazením.")
        self.assertEqual((found["line"], found["column"]), (2, 1))

    def test_characters_that_do_not_belong_to_code(self):
        found = one("x =\u00a01\n")
        self.assertEqual(found["message"], "Řádek obsahuje nedělitelnou mezeru (neviditelný znak U+00A0). Do kódu "
                                           "patří obyčejná mezera.")
        self.assertEqual(found["column"], 4)
        self.assertIn("U+200B", one("x = 1\u200b\n")["message"])
        self.assertTrue(one("x = \u201eabc\u201c\n")["message"].startswith("Typografické uvozovky „ kód nezná."))
        self.assertEqual(one("x = 5 \u2013 3\n")["message"], "Znak \u2013 (dlouhá pomlčka) do kódu nepatří; minus je "
                                                              "krátká pomlčka -.")

    def test_what_the_parser_accepts_and_the_import_refuses(self):
        found = one("def f():\n    x = 1\nreturn x\n")
        self.assertEqual(found["message"], "Řádek s „return“ stojí mimo funkci. Podle odsazení do ní nepatří.")
        self.assertEqual((found["line"], found["detail"]), (3, "'return' outside function"))
        self.assertIn("mimo cyklus", one("for a in b:\n    pass\nbreak\n")["message"])

    def test_indentation_errors_give_the_numbers(self):
        found = one("x = 1\n      y = 2\n")
        self.assertEqual(found["message"], "Řádek je odsazený o 6 mezer, předchozí řádek kódu (ř. 1) odsazený není. "
                                           "Větší odsazení smí mít jen řádek, který následuje za řádkem s dvojtečkou "
                                           "na konci.")
        self.assertEqual((found["line"], found["column"]), (2, 7))
        found = one("def f():\n    if x:\n        y = 1\n     z = 2\n")
        self.assertEqual(found["message"], "Řádek je odsazený o 5 mezer. Řádky nad ním, ke kterým může patřit, mají "
                                           "odsazení 0, 4 nebo 8 (řádek 3 má 8).")
        self.assertEqual((found["line"], found["column"]), (4, 6))
        self.assertEqual(one("if x:\n\ty = 1\n        z = 2\n")["message"],
                         "V odsazení se míchají tabulátory a mezery.")
        found = one("if x:\ny = 1\n")
        self.assertIn("který končí dvojtečkou, musí následovat odsazený řádek", found["message"])
        if NEW_MESSAGES:
            self.assertTrue(found["message"].startswith("Za řádkem 1,"))


class Translations(unittest.TestCase):
    MESSAGES = [
        "Generator expression must be parenthesized", "positional argument follows keyword argument",
        "invalid syntax. Perhaps you forgot a comma?", "invalid syntax",
        "cannot assign to literal here. Maybe you meant '==' instead of '='?",
        "invalid syntax. Maybe you meant '==' or ':=' instead of '='?", "cannot assign to function call",
        "unexpected indent", "expected an indented block after 'if' statement on line 12",
        "expected an indented block", "unindent does not match any outer indentation level",
        "inconsistent use of tabs and spaces in indentation", "invalid non-printable character U+00A0",
        "invalid character '„' (U+201E)", "EOF while scanning triple-quoted string literal",
        "EOL while scanning string literal", "unterminated string literal (detected at line 3)",
        "unterminated f-string literal (detected at line 3)",
        "unterminated triple-quoted string literal (detected at line 9)", "unmatched ')'", "'(' was never closed",
        "closing parenthesis ']' does not match opening parenthesis '('", "expected ':'",
        "':' expected after dictionary key", "invalid decimal literal",
        "leading zeros in decimal integer literals are not permitted; use an 0o prefix for octal integers",
        "Missing parentheses in call to 'print'. Did you mean print(...)?", "unexpected EOF while parsing",
        "expected 'except' or 'finally' block", "'return' outside function", "'break' outside loop",
        "'continue' not properly in loop", "f-string: expecting '}'", "f-string: missing conversion character",
        "(unicode error) 'unicodeescape' codec can't decode bytes in position 2-3: truncated \\UXXXXXXXX escape",
        "unexpected character after line continuation character", "keyword argument repeated: limit",
        "duplicate argument 'a' in function definition",
    ]

    def test_every_common_message_has_a_czech_sentence(self):
        for message in self.MESSAGES:
            plain = checks.python_message(message)
            self.assertNotEqual(plain, "Neplatný zápis.", message)
            self.assertNotIn("{", plain, message)
            self.assertNotIn("!", plain, message)

    def test_wording_of_the_messages_from_the_usability_test(self):
        self.assertEqual(checks.python_message("Generator expression must be parenthesized"),
                         "Výraz s „for“ uvnitř závorek musí být celý v závorkách. Často to znamená čárku navíc "
                         "(například v čísle 20,000).")
        self.assertEqual(checks.python_message("cannot assign to attribute here. Maybe you meant '==' instead of '='?"),
                         "V podmínce se porovnává dvěma znaky ==; jeden znak = ukládá hodnotu.")
        self.assertEqual(checks.python_message("expected an indented block after 'if' statement on line 12"),
                         "Za řádkem 12, který končí dvojtečkou, musí následovat odsazený řádek.")
        self.assertEqual(checks.python_message("'[' was never closed"), "Závorka [ není uzavřená.")
        self.assertEqual(checks.python_message("f-string: expecting '}'"),
                         "V textu se složenými závorkami (f-string) chybí uzavírací závorka }.")
        self.assertEqual(checks.python_message("something new"), "Neplatný zápis.")

    def test_generic_generator_message_when_no_number_is_the_cause(self):
        found = one("f(x for x in y, 1)\n")
        self.assertEqual(found["message"], checks.python_message("Generator expression must be parenthesized"))
        self.assertEqual(found["detail"], "Generator expression must be parenthesized")


class Shape(unittest.TestCase):
    def test_problem_keeps_its_shape(self):
        self.assertEqual(checks.problem(0, "m"), {"line": 1, "column": 0, "message": "m", "detail": "",
                                                  "severity": "error"})
        found = one("x = f(1))\n")
        self.assertEqual(sorted(found), ["column", "detail", "line", "message", "severity"])
        self.assertEqual((found["line"], found["column"], found["detail"]), (1, 9, "unmatched ')'"))

    def test_column_stays_inside_the_line(self):
        for text in ('x = "abc\n', 'x = """abc\ny = 1\n', "x = {1: 2\n", "x = (\n", "if x:\n"):
            found = one(text)
            lines = text.split("\n")
            self.assertTrue(1 <= found["line"] <= len(lines), text)
            self.assertTrue(0 <= found["column"] <= len(lines[found["line"] - 1]) + 1, (text, found))

    def test_valid_code_has_no_problem(self):
        text = ('import os\n\nLIMIT = 20_000\nRATE = 0.5\nNAMES = ["a", "b" "c", f"{LIMIT:,}"]\n\n\n'
                'def f(x, limit=20000):\n    if x > 1_000 and x == limit:\n        return os.sep\n'
                '    return (1, 000)\n')
        self.assertEqual(checks.check_python(text), [])
        self.assertEqual(checks.check("a.py", text), [])

    def test_line_ends_and_odd_texts_never_raise(self):
        found = one("x = 1\r\nif x > 20 000:\r\n    pass\r\n")
        self.assertEqual((found["line"], found["column"], found["message"]), (2, 8, NUMBER % ("20000", "20_000")))
        self.assertEqual(one("x = 1\rif x > 20 000:\r    pass\r")["line"], 2)
        self.assertEqual(one("if x:\n\tif y > 20 000:\n\t\tpass\n")["message"], NUMBER % ("20000", "20_000"))
        self.assertEqual(one("název = 'žluťoučký' 'kůň' 1 2\n")["line"], 1)
        odd = ["", "\n", "\r\n", "\t", "\f", "\x00", "x = 1\x00\n", "\ufeffx = 1\n", "(" * 500, ")" * 50, "[" * 5000,
               "x = '\ud800'\n", '"""', "'", "\\", "x = 1 \\", "if", ":", "ě = 20 000 š\n", "lambda: (yield)\n",
               "x = 20 000" * 300, '"a" ' * 400, "\t \tx = 1\n \t y = 2\n", "é" * 10000, "a\x0cb = 1 2\n"]
        for text in odd:
            for other in ("", "x = 1\n", text):
                for call in (checks.indentation_warnings, checks.value_warnings, checks.python_warnings,
                             checks.edit_warnings):
                    self.assertIsInstance(call(other, text), list)
                    self.assertIsInstance(call(text, other), list)
            for item in checks.check_python(text):
                self.assertEqual(sorted(item), ["column", "detail", "line", "message", "severity"])
                self.assertTrue(item["message"])

    def test_checks_keep_the_console_quiet(self):
        with warnings.catch_warnings(record=True) as shown:
            warnings.simplefilter("always")
            checks.check_python('x = "a\\d"\ny = (1, 2)\n(3, 4)\n')
            checks.edit_warnings("x = 1\n", 'x = "a\\d"\nif x is 1:\n    pass\n')
        self.assertEqual(shown, [])

    def test_large_file_is_diagnosed_in_its_small_piece(self):
        block = ("def f%d(amount):\n    names = ['a', 'b']\n    if amount > %d:\n        return names\n"
                 "    return []\n\n\n")
        parts = [block % (number, number) for number in range(600)]
        text = "".join(parts)
        broken = text.replace("if amount > 450:", "if amount > 45 000:")
        started = time.perf_counter()
        found = one(broken)
        spent = time.perf_counter() - started
        self.assertEqual(found["message"], NUMBER % ("45000", "45_000"))
        self.assertEqual((found["line"], found["column"]), (450 * 7 + 3, 17))
        self.assertLess(spent, 2.0)


class IndentationWarnings(unittest.TestCase):
    OLD = ("def price(amount, vip):\n"
           "    total = amount * 2\n"
           "    if vip:\n"
           "        total = total - 1\n"
           "    if amount > 100:\n"
           "        total = total - 5\n"
           "    return total\n")

    def test_added_line_with_odd_indentation(self):
        new = self.OLD.replace("    return total\n", "    if amount > 500:\n           total = 0\n    return total\n")
        found = checks.indentation_warnings(self.OLD, new)
        self.assertEqual(found, [checks.problem(8, "Řádek 8 je odsazený o 11 mezer; ostatní kód používá násobky 4. "
                                                   "Odsazení určuje, ke které podmínce řádek patří.", column=1,
                                                severity="warning")])
        self.assertEqual(checks.check_python(new), [])                # Python itself accepts the text

    def test_neighbouring_lines_are_one_warning(self):
        new = self.OLD.replace("    return total\n", "    if amount > 500:\n      total = 0\n      vip = False\n"
                                                     "    return total\n")
        found = checks.indentation_warnings(self.OLD, new)
        self.assertEqual([item["message"] for item in found],
                         ["Řádky 8–9 jsou odsazené o 6 mezer; ostatní kód používá násobky 4. Odsazení určuje, ke které "
                          "podmínce řádek patří."])
        self.assertEqual((found[0]["line"], found[0]["severity"]), (8, "warning"))

    def test_changed_indentation_of_an_existing_line(self):
        new = self.OLD.replace("        total = total - 5\n", "         total = total - 5\n")
        found = checks.indentation_warnings(self.OLD, new)
        self.assertEqual([(item["line"], item["message"][:34]) for item in found],
                         [(6, "Řádek 6 je odsazený o 9 mezer; ost")])

    def test_regular_edits_give_no_warning(self):
        same_level = self.OLD.replace("    return total\n",
                                      "    if amount > 500:\n        total = 0\n    return total\n")
        self.assertEqual(checks.indentation_warnings(self.OLD, same_level), [])
        self.assertEqual(checks.indentation_warnings(self.OLD, self.OLD), [])
        self.assertEqual(checks.indentation_warnings(self.OLD, self.OLD.replace("* 2", "* 3")), [])
        continuation = self.OLD.replace("    return total\n", "    total = max(total,\n                0)\n"
                                                              "    note = '''a\n   b'''\n       # comment\n"
                                                              "    return total\n")
        self.assertEqual(checks.indentation_warnings(self.OLD, continuation), [])

    def test_odd_line_that_was_there_before_is_not_reported(self):
        old = self.OLD.replace("        total = total - 5\n", "         total = total - 5\n")
        new = old.replace("total - 5", "total - 7").replace("* 2", "* 3")
        self.assertEqual(checks.indentation_warnings(old, new), [])

    def test_files_with_another_habit_give_no_warning(self):
        two = "def f(a):\n  if a:\n    return 1\n  if a > 1:\n    return 2\n  return 0\n"
        self.assertEqual(checks.indentation_warnings(two, two.replace("  return 0\n", "  if a > 5:\n      return 5\n"
                                                                                      "  return 0\n")), [])
        tabs = "def f(a):\n\tif a:\n\t\treturn 1\n\tif a > 1:\n\t\treturn 2\n\treturn 0\n"
        self.assertEqual(checks.indentation_warnings(tabs, tabs.replace("\treturn 0\n", "\tif a > 5:\n\t   return 5\n"
                                                                                        "\treturn 0\n")), [])
        short = "def f(a):\n    return a\n"
        longer = "def f(a):\n    if a:\n       return 1\n    return a\n"
        self.assertEqual(checks.indentation_warnings(short, longer), [])
        mixed = self.OLD.replace("        total = total - 1\n", "       total = total - 1\n")      # 7 was there already
        self.assertEqual(checks.indentation_warnings(mixed, mixed.replace(
            "    return total\n", "    if amount > 500:\n          total = 0\n    return total\n")), [])

    def test_text_that_does_not_parse_gives_no_warning(self):
        self.assertEqual(checks.indentation_warnings(self.OLD, self.OLD + "       x = 1\n"), [])
        self.assertEqual(checks.indentation_warnings(self.OLD, self.OLD.replace("return total", "return total +")), [])
        new = self.OLD.replace("    return total\n", "    if amount > 500:\n           total = 0\n    return total\n")
        self.assertEqual(len(checks.indentation_warnings("def broken(:\n", new)), 0)      # nothing to compare with

    def test_count_of_spaces_in_czech(self):
        self.assertEqual([checks.spaces(count) for count in (1, 2, 4, 5, 11)],
                         ["1 mezeru", "2 mezery", "4 mezery", "5 mezer", "11 mezer"])


class ValueWarnings(unittest.TestCase):
    OLD = ('ITEMS = [\n    "a",\n    "b",\n]\nMSG = ("first part "\n       "second part")\nLIMIT = 20000\nRATE = 0.5\n'
           'PAIR = (1,2)\n')
    JOINED = ("Texty %s a %s stojí hned za sebou a nic je neodděluje: kód je spojí do jednoho textu. Pokud jde o dvě "
              "položky, patří mezi ně čárka.")

    def messages(self, new: str) -> list:
        self.assertEqual(checks.check_python(new), [])                # all of these are valid Python
        return [(item["line"], item["column"], item["message"], item["severity"])
                for item in checks.value_warnings(self.OLD, new)]

    def test_removed_comma_between_two_items(self):
        self.assertEqual(self.messages(self.OLD.replace('"a",', '"a"')),
                         [(2, 8, self.JOINED % ("„a“", "„b“"), "warning")])

    def test_item_added_without_a_comma(self):
        self.assertEqual(self.messages(self.OLD.replace('    "b",\n', '    "b"\n    "c",\n')),
                         [(3, 8, self.JOINED % ("„b“", "„c“"), "warning")])
        self.assertEqual(self.messages(self.OLD.replace('    "a",\n', '    "x"\n    "a",\n')),
                         [(2, 8, self.JOINED % ("„x“", "„a“"), "warning")])

    def test_pieces_of_one_message_are_left_alone(self):
        self.assertEqual(self.messages(self.OLD.replace("first part", "first piece")), [])
        self.assertEqual(self.messages(self.OLD.replace('"second part")', '"second part"\n       " third")')), [])
        self.assertEqual(self.messages(self.OLD.replace('("first part "', '("zero "\n       "first part "')), [])
        self.assertEqual(self.messages(self.OLD + 'NEW = ("x "\n       "y")\n'), [])
        self.assertEqual(self.messages(self.OLD.replace('"a",', '"a", "c",')), [])

    def test_number_written_with_a_comma(self):
        self.assertEqual(self.messages(self.OLD.replace("20000", "20,000")),
                         [(7, 9, "Zápis 20,000 čte kód jako dvě čísla (20 a 000). Jedno číslo se píše bez čárky, "
                                 "desetinná část se odděluje tečkou: 20000 nebo 20.000.", "warning")])
        self.assertEqual(self.messages(self.OLD.replace("0.5", "0,5")),
                         [(8, 8, "Zápis 0,5 čte kód jako dvě čísla (0 a 5). Desetinná část čísla se odděluje tečkou: "
                                 "0.5.", "warning")])
        self.assertEqual(self.messages(self.OLD.replace("20000", "1,000,000")),
                         [(7, 9, "Zápis 1,000,000 čte kód jako více čísel oddělených čárkami. Jedno číslo se píše bez "
                                 "čárek: 1000000.", "warning")])

    def test_numbers_that_were_there_or_are_inside_a_text(self):
        self.assertEqual(self.messages(self.OLD.replace("PAIR", "COUPLE")), [])          # (1,2) is not new
        self.assertEqual(self.messages(self.OLD.replace("first part", "costs 20,000")), [])
        self.assertEqual(self.messages(self.OLD.replace("20000", "20000  # was 19,000")), [])
        self.assertEqual(self.messages(self.OLD.replace("(1,2)", "(1, 2, 3)")), [])


class PythonWarnings(unittest.TestCase):
    OLD = 'C = [\n    ("a", 1),\n    ("b", 2),\n]\nx = 1\nif x == 1:\n    pass\n'

    def test_missing_comma_between_two_bracketed_items(self):
        new = self.OLD.replace('("a", 1),', '("a", 1)')
        self.assertEqual(checks.check_python(new), [])
        found = checks.python_warnings(self.OLD, new)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["line"], found[0]["severity"]), (2, "warning"))
        self.assertEqual(found[0]["message"], "Za položkou na tomto řádku chybí čárka nebo jiný znak: kód ji čte jako "
                                              "volání funkce a při spuštění na tomto místě skončí chybou.")
        self.assertIn("perhaps you missed a comma", found[0]["detail"])

    def test_is_with_a_number(self):
        found = checks.python_warnings(self.OLD, self.OLD.replace("x == 1", "x is 1"))
        self.assertEqual([(item["line"], item["message"]) for item in found],
                         [(6, "Slovo „is“ neporovnává hodnoty čísel a textů; hodnoty se porovnávají znaky == a !=.")])

    def test_only_what_the_edit_brought(self):
        old = self.OLD.replace("x == 1", "x is 1")
        self.assertEqual(checks.python_warnings(old, old.replace("x = 1", "x = 2")), [])
        self.assertEqual(checks.python_warnings(self.OLD, self.OLD.replace("x = 1", "x = 2")), [])
        self.assertEqual(checks.python_warnings(self.OLD, self.OLD + "def broken(:\n"), [])

    def test_all_warnings_together_in_the_order_of_lines(self):
        new = ('C = [\n    ("a", 1)\n    ("b", 2),\n]\nx = 1,5\nif x == 1:\n       pass\nif x:\n    pass\n'
               'if x:\n    pass\nif x:\n    pass\n')
        old = self.OLD + "if x:\n    pass\nif x:\n    pass\nif x:\n    pass\n"
        found = checks.edit_warnings(old, new)
        self.assertEqual([item["line"] for item in found], [2, 5, 7])
        self.assertEqual({item["severity"] for item in found}, {"warning"})
        self.assertEqual(checks.edit_warnings(old, old), [])


if __name__ == "__main__":
    unittest.main()
