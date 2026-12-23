with P_Insertion_Sort;
procedure Vector_Checks with SPARK_Mode is
   use P_Insertion_Sort;
   Empty : Int_Array (1 .. 0) := (others => 0);
   V2 : Int_Array (0 .. 2) := (3, 1, 2);
   V3 : Int_Array (0 .. 2) := (2, 2, -1);
   V4 : Int_Array (0 .. 4) := (5, 4, 3, 2, 1);
   Length : Natural;
begin
   Insertion_Sort (Empty, Length);
   pragma Assert (Length = 0);
   Insertion_Sort (V2, Length);
   pragma Assert (Sorted (V2));
   pragma Assert
     (Occurrences (V2, 1) = 1
      and then Occurrences (V2, 2) = 1
      and then Occurrences (V2, 3) = 1);
   pragma Assert (Length = 3 and then V2 = (1, 2, 3));
   Insertion_Sort (V3, Length);
   pragma Assert (Sorted (V3));
   pragma Assert
     (Occurrences (V3, -1) = 1 and then Occurrences (V3, 2) = 2);
   pragma Assert (Length = 3 and then V3 = (-1, 2, 2));
   Insertion_Sort (V4, Length);
   pragma Assert (Sorted (V4));
   pragma Assert
     (Occurrences (V4, 1) = 1
      and then Occurrences (V4, 2) = 1
      and then Occurrences (V4, 3) = 1
      and then Occurrences (V4, 4) = 1
      and then Occurrences (V4, 5) = 1);
   pragma Assert
     (V4 (0) = 1 or else V4 (1) = 1 or else V4 (2) = 1
      or else V4 (3) = 1 or else V4 (4) = 1);
   pragma Assert
     (V4 (0) = 2 or else V4 (1) = 2 or else V4 (2) = 2
      or else V4 (3) = 2 or else V4 (4) = 2);
   pragma Assert
     (V4 (0) = 3 or else V4 (1) = 3 or else V4 (2) = 3
      or else V4 (3) = 3 or else V4 (4) = 3);
   pragma Assert
     (V4 (0) = 4 or else V4 (1) = 4 or else V4 (2) = 4
      or else V4 (3) = 4 or else V4 (4) = 4);
   pragma Assert
     (V4 (0) = 5 or else V4 (1) = 5 or else V4 (2) = 5
      or else V4 (3) = 5 or else V4 (4) = 5);
   pragma Assert
     (Length = 5
      and then V4 (0) = 1
      and then V4 (1) = 2
      and then V4 (2) = 3
      and then V4 (3) = 4
      and then V4 (4) = 5);
end Vector_Checks;
