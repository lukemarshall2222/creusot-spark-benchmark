package body P_Insertion_Sort with SPARK_Mode is
   function Is_Set
     (Before : Int_Array;
      Index  : Integer;
      Item   : Integer;
      After  : Int_Array) return Boolean is
     (Before'First = After'First
      and then Before'Last = After'Last
      and then After (Index) = Item
      and then
        (for all K in Before'Range =>
           (if K /= Index then After (K) = Before (K))))
     with Ghost,
          Pre => Index in Before'Range;

   procedure Occurrences_Equal
     (Left, Right : Int_Array; Item : Integer)
     with Ghost,
          Pre  => Left = Right
            and then Left'Length <= 4_096
            and then Right'Length <= 4_096
            and then Left'First > Integer'First
            and then Right'First > Integer'First,
          Post => Occurrences (Left, Item) = Occurrences (Right, Item),
          Subprogram_Variant => (Decreases => Left'Length)
   is
   begin
      if Left'Length > 0 then
         declare
            Left_Prefix  : constant Int_Array := Remove_Last (Left);
            Right_Prefix : constant Int_Array := Remove_Last (Right);
         begin
            pragma Assert (Left_Prefix = Right_Prefix);
            pragma Assert (Left (Left'Last) = Right (Right'Last));
            Occurrences_Equal (Left_Prefix, Right_Prefix, Item);
         end;
      end if;
   end Occurrences_Equal;

   procedure Occurrences_Set
     (Before : Int_Array;
      After  : Int_Array;
      Index  : Integer;
      Item   : Integer;
      Query  : Integer)
     with Ghost,
          Pre  => Index in Before'Range
            and then Before'Length <= 4_096
            and then Before'First > Integer'First
            and then Is_Set (Before, Index, Item, After),
          Post =>
            (if Item = Before (Index) then
               Occurrences (After, Query) = Occurrences (Before, Query)
             elsif Item = Query then
               Occurrences (After, Query) = Occurrences (Before, Query) + 1
             elsif Before (Index) = Query then
               Occurrences (After, Query) = Occurrences (Before, Query) - 1
             else Occurrences (After, Query) = Occurrences (Before, Query)),
          Subprogram_Variant => (Decreases => Before'Length)
   is
      Prefix : Int_Array := Remove_Last (Before);
   begin
      if Index = Before'Last then
         Occurrences_Equal (Prefix, Remove_Last (After), Query);
      else
         Prefix (Index) := Item;
         Occurrences_Equal (Remove_Last (After), Prefix, Query);
         Occurrences_Set
           (Remove_Last (Before), Prefix, Index, Item, Query);
      end if;
   end Occurrences_Set;

   procedure Swap (Values : in out Int_Array; Left, Right : Integer)
     with
       Pre  => Left in Values'Range and then Right in Values'Range
         and then Values'Length <= 4_096
         and then Values'First > Integer'First,
       Post => Values (Left) = Values'Old (Right)
         and then Values (Right) = Values'Old (Left)
         and then
           (for all K in Values'Range =>
              (if K /= Left and then K /= Right then
                 Values (K) = Values'Old (K)))
         and then Same_Multiset (Values, Values'Old)
   is
      Initial     : constant Int_Array (Values'Range) := Values with Ghost;
      After_First : Int_Array (Values'Range) with Ghost;
      Temporary   : constant Integer := Values (Left);

      procedure Prove_Permutation with
        Ghost,
        Pre  => Initial'Length <= 4_096
          and then After_First'Length <= 4_096
          and then Values'Length <= 4_096
          and then Initial'First > Integer'First
          and then After_First'First > Integer'First
          and then Values'First > Integer'First
          and then Left in Initial'Range
          and then Right in Initial'Range
          and then Is_Set
            (Initial, Left, Initial (Right), After_First)
          and then Is_Set
            (After_First, Right, Initial (Left), Values),
        Post => Same_Multiset (Values, Initial)
      is
      begin
         for Item in Integer loop
            Occurrences_Set
              (Initial, After_First, Left, Initial (Right), Item);
            Occurrences_Set
              (After_First, Values, Right, Initial (Left), Item);
            pragma Loop_Invariant
              (for all Query in Integer'First .. Item =>
                 Occurrences (Values, Query) =
                 Occurrences (Initial, Query));
         end loop;
      end Prove_Permutation;
   begin
      Values (Left) := Values (Right);
      After_First := Values;
      Values (Right) := Temporary;
      Prove_Permutation;
   end Swap;

   function Sorted_Range
     (Values : Int_Array; First, Last_Exclusive : Integer) return Boolean is
     (for all I in Values'Range =>
        (for all J in Values'Range =>
           (if First <= I and then I < J and then J < Last_Exclusive
            then Values (I) <= Values (J))))
     with Ghost;

   procedure Insertion_Sort
     (Values        : in out Int_Array;
      Result_Length : out Natural)
   is
      Initial : constant Int_Array (Values'Range) := Values with Ghost;
   begin
      if Values'Length > 1 then
         for I in Values'First + 1 .. Values'Last loop
            declare
               J : Integer := I;
            begin
               while J > Values'First loop
                  pragma Loop_Invariant (J in Values'First + 1 .. I);
                  pragma Loop_Invariant (Same_Multiset (Values, Initial));
                  pragma Loop_Invariant
                    (for all A in Values'Range =>
                       (for all B in Values'Range =>
                          (if Values'First <= A
                             and then A <= B
                             and then B <= I
                             and then A /= J
                             and then B /= J
                           then Values (A) <= Values (B))));
                  pragma Loop_Invariant
                    (for all A in Values'Range =>
                       (if J + 1 <= A and then A <= I
                        then Values (J) < Values (A)));
                  pragma Loop_Variant (Decreases => J); -- SPARK-IS-TERMINATION / IS-5
                  exit when Values (J - 1) <= Values (J);
                  Swap (Values, J - 1, J);
                  J := J - 1;
               end loop;
            end;
            pragma Loop_Invariant
              (Sorted_Range (Values, Values'First, I + 1));
            pragma Loop_Invariant (Same_Multiset (Values, Initial));
         end loop;
      end if;
      for I in Values'Range loop
         Values (I) := 0;
         pragma Loop_Invariant (for all K in Values'First .. I => Values (K) = 0);
      end loop;
      Result_Length := Values'Length;
   end Insertion_Sort;
end P_Insertion_Sort;
