with P_Binary_Heap;
procedure Vector_Checks with SPARK_Mode is
   use P_Binary_Heap;
   V1 : Int_Array (0 .. 3) := (9, 5, 7, 0);
   V2 : Int_Array (0 .. 0) := (0 => 0);
   V3 : Int_Array (0 .. 3) := (5, 3, 4, 0);
   V4 : Int_Array (0 .. 7) := (10, 9, 8, 7, 6, 5, 4, 0);
   Root : Integer;
begin
   Push (V1, 8, Root);
   pragma Assert (Root = 9 and then Is_Max_Heap (V1));
   Push (V2, 4, Root);
   pragma Assert (Root = 4 and then Is_Max_Heap (V2));
   Push (V3, 6, Root);
   pragma Assert (Root = 6 and then Is_Max_Heap (V3));
   Push (V4, 3, Root);
   pragma Assert (Root = 10 and then Is_Max_Heap (V4));
end Vector_Checks;
