with Binary_Search;

procedure Vector_Checks with SPARK_Mode is
   use Binary_Search;
   Empty : constant Integer_Array (0 .. -1) := (others => 0);
   One : constant Integer_Array := (0 => 5);
   Five : constant Integer_Array := (0 => 1, 1 => 3, 2 => 5, 3 => 7, 4 => 9);
   Negative : constant Integer_Array := (0 => -8, 1 => -3, 2 => 0, 3 => 4, 4 => 11);
begin
   pragma Assert (Search (Empty, 7) = -1);             -- empty
   pragma Assert (Search (One, 5) = 0);                -- singleton-found
   pragma Assert (Search (One, 4) = -1);               -- singleton-absent
   pragma Assert (Search (Five, 1) = 0);               -- first
   pragma Assert (Search (Five, 5) = 2);               -- middle
   pragma Assert (Search (Five, 9) = 4);               -- last
   pragma Assert (Search (Five, 0) = -1);              -- below
   pragma Assert (Search (Five, 6) = -1);              -- gap
   pragma Assert (Search (Five, 10) = -1);             -- above
   pragma Assert (Search (Negative, -3) = 1);          -- negative
end Vector_Checks;
