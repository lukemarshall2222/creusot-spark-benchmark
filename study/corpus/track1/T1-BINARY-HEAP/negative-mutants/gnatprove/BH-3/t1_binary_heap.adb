package body P_Binary_Heap with SPARK_Mode is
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

   procedure Multiset_Transitive (Left, Middle, Right : Int_Array)
     with Ghost,
          Pre  => Left'Length <= 4_096
            and then Middle'Length <= 4_096
            and then Right'Length <= 4_096
            and then Left'First > Integer'First
            and then Middle'First > Integer'First
            and then Right'First > Integer'First
            and then Same_Multiset (Left, Middle)
            and then Same_Multiset (Middle, Right),
          Post => Same_Multiset (Left, Right)
   is
   begin
      null;
   end Multiset_Transitive;

   procedure Prove_Replacement
     (Before, After : Int_Array; Item : Integer)
     with Ghost,
          Pre  => Before'Length in 1 .. 4_096
            and then Before'First > Integer'First
            and then Is_Set (Before, Before'Last, Item, After),
          Post => Replacement_Multiset (After, Before, Item)
   is
   begin
      for Query in Integer loop
         Occurrences_Set
           (Before, After, Before'Last, Item, Query);
         pragma Loop_Invariant
           (for all Value in Integer'First .. Query =>
              (if Item = Before (Before'Last) then
                 Occurrences (After, Value) = Occurrences (Before, Value)
               elsif Value = Item then
                 Occurrences (After, Value) = Occurrences (Before, Value) + 1
               elsif Value = Before (Before'Last) then
                 Occurrences (After, Value) + 1 = Occurrences (Before, Value)
               else Occurrences (After, Value) = Occurrences (Before, Value)));
      end loop;
   end Prove_Replacement;

   procedure Replacement_Transitive
     (After, Inserted, Before : Int_Array; Item : Integer)
     with Ghost,
          Pre  => After'Length <= 4_096
            and then Inserted'Length <= 4_096
            and then Before'Length <= 4_096
            and then After'First > Integer'First
            and then Inserted'First > Integer'First
            and then Before'First > Integer'First
            and then Same_Multiset (After, Inserted)
            and then Replacement_Multiset (Inserted, Before, Item),
          Post => Replacement_Multiset (After, Before, Item)
   is
   begin
      null;
   end Replacement_Transitive;

   procedure Prove_Root_Max
     (Values : Int_Array; Index : Integer)
     with Ghost,
          Pre  => Values'Length in 1 .. 4_096
            and then Values'First > Integer'First
            and then Values'Last < Integer'Last
            and then Is_Max_Heap (Values)
            and then Index in Values'Range,
          Post => Values (Index) <= Values (Values'First),
          Subprogram_Variant =>
            (Decreases => Long_Long_Integer (Index) -
              Long_Long_Integer (Values'First))
   is
   begin
      if Index > Values'First then
         Prove_Root_Max (Values, Parent (Index, Values'First));
      end if;
   end Prove_Root_Max;

   procedure Prove_All_Below_Root (Values : Int_Array)
     with Ghost,
          Pre  => Values'Length in 1 .. 4_096
            and then Values'First > Integer'First
            and then Values'Last < Integer'Last
            and then Is_Max_Heap (Values),
          Post =>
            (for all I in Values'Range =>
               Values (I) <= Values (Values'First))
   is
   begin
      for I in Values'Range loop
         Prove_Root_Max (Values, I);
         pragma Loop_Invariant
           (for all J in Values'First .. I =>
              Values (J) <= Values (Values'First));
      end loop;
   end Prove_All_Below_Root;

   procedure Push
     (Values : in out Int_Array;
      Item   : Integer;
      Root   : out Integer)
   is
      Before   : constant Int_Array (Values'Range) := Values with Ghost;
      Inserted : Int_Array (Values'Range) := Values with Ghost;
      Index    : Integer := Values'Last;
   begin
      Values (Values'Last) := Item;
      Inserted := Values;
      Prove_Replacement (Before, Inserted, Item);

      while Index > Values'First loop
         pragma Loop_Invariant (Index in Values'Range);
         pragma Loop_Invariant (Same_Multiset (Values, Inserted));
         pragma Loop_Invariant (Values (Index) = Item);
         pragma Loop_Invariant
           (if Index > Values'First then
              Values (Values'First) = Before (Before'First));
         pragma Loop_Invariant
           (if Index = Values'First then
              Values'Length = 1 or else Before (Before'First) <= Item);
         pragma Loop_Invariant
           (for all Child in Values'Range =>
              (if Values'First < Child
                 and then Child /= Index
               then Values (Child) <=
                 Values (Parent (Child, Values'First))));
         pragma Loop_Invariant
           (if Index > Values'First then
              (for all Child in Values'Range =>
                 (if Values'First < Child
                    and then Parent (Child, Values'First) = Index
                  then Values (Child) <=
                    Values (Parent (Index, Values'First)))));
         pragma Loop_Variant (Decreases => Index); -- SPARK-BH-TERMINATION / BH-6
         declare
            Parent_Index : constant Integer :=
              Parent (Index, Values'First);
         begin
            exit when Values (Parent_Index) >= Values (Index);
            pragma Assert
              (for all Child in Values'Range =>
                 (if Values'First < Child
                    and then Child /= Index
                    and then Parent (Child, Values'First) = Parent_Index
                  then Values (Child) <= Values (Index)));
            declare
               Previous : constant Int_Array (Values'Range) := Values with Ghost;
            begin
               Swap (Values, Parent_Index, Index);
               Multiset_Transitive (Values, Previous, Inserted);
            end;
            Index := Parent_Index;
         end;
      end loop;

      pragma Assert (Is_Max_Heap (Values));
      Replacement_Transitive (Values, Inserted, Before, Item);
      Prove_All_Below_Root (Values);
      pragma Assert
        (Values (Values'First) =
           (if Values'Length = 1 then Item
            else Integer'Max (Item, Before (Before'First))));
      if Values'Length > 1 then Values (Values'Last) := Values (Parent (Values'Last, Values'First)); end if;
      Root := Values (Values'First);
   end Push;
end P_Binary_Heap;
