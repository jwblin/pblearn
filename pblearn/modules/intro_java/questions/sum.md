---
id: java.sum
type: code
title: Writing a method and testing it with assert
teaches: java_basics
language: java
---
Define a method, `public static int sum(int[] nums)`, that returns
the sum of the array's elements. The top-level public class must be
named `Main`.

A `tests` block checks your method directly, by calling it -- unlike
`stdin`/`expected`, it never runs your `main()` method at all, so
there's no need to write one here.

```starter
public class Main {
    public static int sum(int[] nums) {
        // your code here
        return 0;
    }
}
```

```tests
assert Main.sum(new int[] {1, 2, 3}) == 6;
assert Main.sum(new int[] {}) == 0;
```
