---
id: java.echo
type: code
title: Reading input in Java
teaches: java_basics
language: java
---
Write a Java program that reads a line from standard input and
prints `Hello, ` followed by that line and `!`. The top-level public
class must be named `Main`.

```starter
import java.util.Scanner;

public class Main {
    public static void main(String[] args) {
        Scanner scanner = new Scanner(System.in);
        // your code here
    }
}
```

```stdin
Ada
```

```expected
Hello, Ada!
```
