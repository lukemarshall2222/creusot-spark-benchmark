package P_Binary_Heap with SPARK_Mode is
   type Int_Array is array (Integer range <>) of Integer;

   function Parent (Index, First : Integer) return Integer is
     (First + Integer
        ((Long_Long_Integer (Index) - Long_Long_Integer (First) - 1) / 2))
     with Pre => Index > First
       and then Long_Long_Integer (Index) - Long_Long_Integer (First) <= 4_096;

   function Is_Max_Heap_Prefix
     (Values : Int_Array; Last_Exclusive : Integer) return Boolean is
     (for all Child in Values'Range =>
        (if Values'First < Child and then Child < Last_Exclusive
         then Values (Child) <= Values (Parent (Child, Values'First))))
     with Ghost,
          Pre => Values'Length <= 4_096;

   function Is_Max_Heap (Values : Int_Array) return Boolean is
     (for all Child in Values'Range =>
        (if Values'First < Child
         then Values (Child) <= Values (Parent (Child, Values'First))))
     with Ghost,
          Pre => Values'Length <= 4_096;

   function Remove_Last (Values : Int_Array) return Int_Array is
     (Values (Values'First .. Values'Last - 1))
     with Ghost,
          Pre => Values'Length > 0
            and then Values'Length <= 4_096
            and then Values'First > Integer'First;

   function Occurrences (Values : Int_Array; Item : Integer) return Natural is
     (if Values'Length = 0 then 0
      elsif Values (Values'Last) = Item then
        Occurrences (Remove_Last (Values), Item) + 1
      else Occurrences (Remove_Last (Values), Item))
     with Ghost,
          Pre => Values'Length <= 4_096
            and then Values'First > Integer'First,
          Subprogram_Variant => (Decreases => Values'Length),
          Post => Occurrences'Result <= Values'Length;

   function Same_Multiset (Left, Right : Int_Array) return Boolean is
     (Left'Length = Right'Length
      and then
        (for all Item in Integer =>
           Occurrences (Left, Item) = Occurrences (Right, Item)))
     with Ghost,
          Pre => Left'Length <= 4_096
            and then Right'Length <= 4_096
            and then Left'First > Integer'First
            and then Right'First > Integer'First;

   function Replacement_Multiset
     (After, Before : Int_Array; Item : Integer) return Boolean is
     (After'Length = Before'Length
      and then After'Length > 0
      and then
        (for all Query in Integer =>
           (if Item = Before (Before'Last) then
              Occurrences (After, Query) = Occurrences (Before, Query)
            elsif Query = Item then
              Occurrences (After, Query) = Occurrences (Before, Query) + 1
            elsif Query = Before (Before'Last) then
              Occurrences (After, Query) + 1 = Occurrences (Before, Query)
            else Occurrences (After, Query) = Occurrences (Before, Query))))
     with Ghost,
          Pre => After'Length <= 4_096
            and then Before'Length <= 4_096
            and then After'First > Integer'First
            and then Before'First > Integer'First;

   procedure Push
     (Values : in out Int_Array;
      Item   : Integer;
      Root   : out Integer)
     with
       Pre  => Values'Length in 1 .. 4_096 -- SPARK-BH-INPUT / BH-1
         and then Values'First > Integer'First
         and then Values'Last < Integer'Last
         and then Is_Max_Heap_Prefix (Values, Values'Last),
       Post => Values'Length = Values'Old'Length -- SPARK-BH-LENGTH / BH-2
         and then Is_Max_Heap (Values)           -- SPARK-BH-ORDER / BH-3
         and then Replacement_Multiset
           (Values, Values'Old, Item)             -- SPARK-BH-CONTENTS / BH-4
         and then Root = Values (Values'First)
         and then Root =
           (if Values'Length = 1 then Item
            else Integer'Max (Item, Values'Old (Values'First)))
         and then
           (for all I in Values'Range =>
              Values (I) <= Root);                -- SPARK-BH-RESULT / BH-5
end P_Binary_Heap;
